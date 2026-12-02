class DSBX_TakeClient : DSBX_TakeEngine
{
	bool m_HasLoaded;
	string m_LoadedEpoch;
	string m_LoadedTakeId;
	string m_LoadedCamHash;
	bool m_TakeActive;

	bool m_GoPendingStart;
	float m_GoRecvMs;
	string m_GoEpoch;
	string m_GoTakeId;

	string m_PendingStopEpoch;
	string m_PendingStopTakeId;
	bool m_StopRetrying;
	float m_StopStartedMs;
	float m_StopNextSendMs;

	void DSBX_TakeClient()
	{
		m_HasLoaded = false;
		m_LoadedEpoch = "";
		m_LoadedTakeId = "";
		m_LoadedCamHash = "";
		m_TakeActive = false;
		m_GoPendingStart = false;
		m_GoRecvMs = 0.0;
		m_GoEpoch = "";
		m_GoTakeId = "";
		m_PendingStopEpoch = "";
		m_PendingStopTakeId = "";
		m_StopRetrying = false;
		m_StopStartedMs = 0.0;
		m_StopNextSendMs = 0.0;
	}

	float NowMs()
	{
		if (!g_Game)
		{
			return 0.0;
		}
		return g_Game.GetTickTime() * 1000.0;
	}

	void ReleaseTakeCamera()
	{
		DSBX_CamClient cam = DSBX_CamClient.Cast(DSBX_CamEngineRegistry.Get());
		if (cam && cam.IsTakeActive())
		{
			cam.Stop();
		}
	}

	bool IsMenuOrChatOpen()
	{
		if (!g_Game)
		{
			return true;
		}
		UIManager ui = g_Game.GetUIManager();
		if (!ui)
		{
			return false;
		}
		if (ui.GetMenu() != null)
		{
			return true;
		}
		if (ui.IsMenuOpen(MENU_CHAT_INPUT))
		{
			return true;
		}
		return false;
	}

	override string CamLoad(DSBX_Peer peer, DSBX_Args args)
	{
		if (!peer || !args || args.take_id == "" || args.cam_hash == "" || peer.m_Epoch == "")
		{
			return "bad_args";
		}
		DSBX_CamClient cam = DSBX_CamClient.Cast(DSBX_CamEngineRegistry.Get());
		if (!cam)
		{
			return "bad_args";
		}
		string err = cam.LoadTakePath(args);
		if (err != "")
		{
			return err;
		}
		m_HasLoaded = true;
		m_LoadedEpoch = peer.m_Epoch;
		m_LoadedTakeId = args.take_id;
		m_LoadedCamHash = args.cam_hash;
		m_TakeActive = false;
		m_GoPendingStart = false;
		if (g_Game)
		{
			Param3<string, string, string> p = new Param3<string, string, string>(m_LoadedEpoch, m_LoadedTakeId, m_LoadedCamHash);
			g_Game.RPCSingleParam(null, DSBX_RPC_TAKE_READY, p, true, null);
		}
		return "";
	}

	override string ReadyJson()
	{
		string tidJson = DSBX_Wire.WireText(m_LoadedTakeId);
		string hashJson = DSBX_Wire.WireText(m_LoadedCamHash);
		return "{\"ready\":{\"take_id\":" + tidJson + ",\"cam_hash\":" + hashJson + "}}";
	}

	override void OnRpc(PlayerIdentity sender, int rpcType, ParamsReadContext ctx)
	{
		if (!ctx)
		{
			return;
		}
		if (rpcType == DSBX_RPC_TAKE_GO)
		{
			Param3<string, string, string> pGo = new Param3<string, string, string>("", "", "");
			if (!ctx.Read(pGo))
			{
				return;
			}
			if (!m_HasLoaded || pGo.param1 != m_LoadedEpoch || pGo.param2 != m_LoadedTakeId || pGo.param3 != m_LoadedCamHash)
			{
				return;
			}
			if (m_PendingStopEpoch == pGo.param1 && m_PendingStopTakeId == pGo.param2)
			{
				return;
			}
			if (m_TakeActive || m_GoPendingStart)
			{
				return;
			}
			m_GoRecvMs = NowMs();
			m_GoEpoch = pGo.param1;
			m_GoTakeId = pGo.param2;
			m_GoPendingStart = true;
			return;
		}
		if (rpcType == DSBX_RPC_TAKE_END)
		{
			Param4<string, string, string, string> pEnd = new Param4<string, string, string, string>("", "", "", "");
			if (!ctx.Read(pEnd))
			{
				return;
			}
			if (m_HasLoaded && pEnd.param1 == m_LoadedEpoch && pEnd.param2 == m_LoadedTakeId)
			{
				if (pEnd.param3 == "terminada")
				{
					m_GoPendingStart = false;
					if (!m_TakeActive)
					{
						m_HasLoaded = false;
					}
				}
				else
				{
					ReleaseTakeCamera();
					m_GoPendingStart = false;
					m_TakeActive = false;
					m_HasLoaded = false;
				}
			}
			return;
		}
		if (rpcType == DSBX_RPC_TAKE_STOP_ACK)
		{
			Param4<string, string, string, string> pAck = new Param4<string, string, string, string>("", "", "", "");
			if (!ctx.Read(pAck))
			{
				return;
			}
			if (pAck.param1 == m_PendingStopEpoch && pAck.param2 == m_PendingStopTakeId)
			{
				m_StopRetrying = false;
			}
		}
	}

	override void OnEpochChanged(string newEpoch)
	{
		if (m_StopRetrying && m_PendingStopEpoch != newEpoch)
		{
			m_StopRetrying = false;
		}
		if (m_HasLoaded && m_LoadedEpoch != newEpoch)
		{
			ReleaseTakeCamera();
			m_HasLoaded = false;
			m_GoPendingStart = false;
			m_TakeActive = false;
		}
	}

	override void Tick(float timeslice)
	{
		float now = NowMs();
		if (m_GoPendingStart)
		{
			m_GoPendingStart = false;
			if (m_HasLoaded && m_GoEpoch == m_LoadedEpoch && m_GoTakeId == m_LoadedTakeId && !(m_PendingStopEpoch == m_GoEpoch && m_PendingStopTakeId == m_GoTakeId))
			{
				DSBX_CamClient camGo = DSBX_CamClient.Cast(DSBX_CamEngineRegistry.Get());
				if (camGo && camGo.StartTakePath())
				{
					m_TakeActive = camGo.IsTakeActive();
					float cStart = NowMs();
					int d1 = (int)Math.Round(cStart - m_GoRecvMs);
					if (d1 < 0)
					{
						d1 = 0;
					}
					float cAck = NowMs();
					int d2 = (int)Math.Round(cAck - cStart);
					if (d2 < 0)
					{
						d2 = 0;
					}
					if (g_Game)
					{
						Param4<string, string, int, int> ackP = new Param4<string, string, int, int>(m_GoEpoch, m_GoTakeId, d1, d2);
						g_Game.RPCSingleParam(null, DSBX_RPC_TAKE_CAM_ACK, ackP, true, null);
					}
				}
			}
		}
		if (m_TakeActive)
		{
			DSBX_CamClient camChk = DSBX_CamClient.Cast(DSBX_CamEngineRegistry.Get());
			if (!camChk || !camChk.IsTakeActive())
			{
				m_TakeActive = false;
				m_HasLoaded = false;
			}
		}
		DSBX_Peer peer = DSBX_Peer.s_ClientPeer;
		if (m_TakeActive && peer && peer.IsLeaseExpired(now))
		{
			ReleaseTakeCamera();
			m_TakeActive = false;
		}
		if (m_HasLoaded && !(m_PendingStopEpoch == m_LoadedEpoch && m_PendingStopTakeId == m_LoadedTakeId))
		{
			if (!IsMenuOrChatOpen() && g_Game)
			{
				Input userInp = g_Game.GetInput();
				if (userInp && userInp.LocalPress("UADsbxTakeStop"))
				{
					m_PendingStopEpoch = m_LoadedEpoch;
					m_PendingStopTakeId = m_LoadedTakeId;
					m_GoPendingStart = false;
					ReleaseTakeCamera();
					m_TakeActive = false;
					m_HasLoaded = false;
					m_StopRetrying = true;
					m_StopStartedMs = now;
					m_StopNextSendMs = now + DSBX_Const.TAKE_STOP_RETRY_MS;
					Param2<string, string> stopP = new Param2<string, string>(m_PendingStopEpoch, m_PendingStopTakeId);
					g_Game.RPCSingleParam(null, DSBX_RPC_TAKE_STOP_KEY, stopP, true, null);
				}
			}
		}
		if (m_StopRetrying)
		{
			int leaseWin = DSBX_Const.DEFAULT_LEASE_MS;
			if (peer && peer.m_LeaseMs > 0)
			{
				leaseWin = peer.m_LeaseMs;
			}
			if ((now - m_StopStartedMs) > leaseWin)
			{
				m_StopRetrying = false;
			}
			else if (now >= m_StopNextSendMs)
			{
				m_StopNextSendMs = now + DSBX_Const.TAKE_STOP_RETRY_MS;
				if (g_Game)
				{
					Param2<string, string> retryP = new Param2<string, string>(m_PendingStopEpoch, m_PendingStopTakeId);
					g_Game.RPCSingleParam(null, DSBX_RPC_TAKE_STOP_KEY, retryP, true, null);
				}
			}
		}
	}

	override void Shutdown()
	{
		ReleaseTakeCamera();
		m_HasLoaded = false;
		m_TakeActive = false;
		m_GoPendingStart = false;
		m_StopRetrying = false;
	}
}

modded class MissionGameplay
{
	override void OnMissionStart()
	{
		super.OnMissionStart();
		DSBX_TakeEngineRegistry.RegisterClient(new DSBX_TakeClient());
	}

	override void OnMissionFinish()
	{
		DSBX_TakeEngineRegistry.GetClient().Shutdown();
		super.OnMissionFinish();
	}

	override void OnUpdate(float timeslice)
	{
		super.OnUpdate(timeslice);
		DSBX_TakeEngineRegistry.GetClient().Tick(timeslice);
	}
}
