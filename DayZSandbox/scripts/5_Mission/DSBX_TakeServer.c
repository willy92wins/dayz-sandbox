class DSBX_TakeServer : DSBX_TakeEngine
{
	static const float DIRECTOR_FAR_M = 150.0;
	static const float DIRECTOR_NEAR_M = 60.0;
	static const float DIRECTOR_LOOK_MS = 500.0;

	string m_TakeId;
	string m_Epoch;
	string m_State;
	string m_Origin;
	int m_TMs;
	int m_DurMs;
	ref array<string> m_Bad;

	bool m_HadGo;
	float m_GoMs;
	int m_GoFrame;

	PlayerBase m_Director;
	PlayerIdentity m_DirectorIdentity;
	string m_DirectorUid;
	PlayerBase m_Guarded;
	bool m_SavedAllowDamage;
	float m_NextLookMs;

	string m_ReadyEpoch;
	string m_ReadyTakeId;
	string m_ReadyCamHash;

	int m_CamLoMs;
	int m_CamHiMs;
	ref array<string> m_ActorLids;
	ref DSBX_SceneGen m_TakeSceneGen;
	ref DSBX_Generation m_TakeWorldGen;

	string m_PrevTakeId;
	bool m_PrevHadGo;
	ref array<string> m_PrevSkewPages;

	void DSBX_TakeServer()
	{
		m_TakeId = "";
		m_Epoch = "";
		m_State = "ninguna";
		m_Origin = "";
		m_TMs = 0;
		m_DurMs = 0;
		m_Bad = new array<string>();
		m_HadGo = false;
		m_GoMs = 0.0;
		m_GoFrame = 0;
		m_Director = null;
		m_DirectorIdentity = null;
		m_DirectorUid = "";
		m_Guarded = null;
		m_SavedAllowDamage = true;
		m_NextLookMs = 0.0;
		m_ReadyEpoch = "";
		m_ReadyTakeId = "";
		m_ReadyCamHash = "";
		m_CamLoMs = -1;
		m_CamHiMs = -1;
		m_ActorLids = new array<string>();
		m_TakeSceneGen = null;
		m_TakeWorldGen = null;
		m_PrevTakeId = "";
		m_PrevHadGo = false;
		m_PrevSkewPages = new array<string>();
	}

	float NowMs()
	{
		if (!g_Game)
		{
			return 0.0;
		}
		return g_Game.GetTickTime() * 1000.0;
	}

	PlayerBase FindDirector()
	{
		array<Man> players = new array<Man>();
		if (g_Game)
		{
			g_Game.GetPlayers(players);
		}
		int pi = 0;
		while (pi < players.Count())
		{
			PlayerBase pb = PlayerBase.Cast(players.Get(pi));
			if (pb && pb.IsAlive() && pb.GetIdentity())
			{
				return pb;
			}
			pi = pi + 1;
		}
		return null;
	}

	// Quien dirige no recibe daño ni lo persiguen infectados o animales.
	void Guard(PlayerBase player)
	{
		if (!player || player == m_Guarded)
		{
			return;
		}
		Unguard();
		m_Guarded = player;
		m_SavedAllowDamage = m_Guarded.GetAllowDamage();
		m_Guarded.SetAllowDamage(false);
		m_Guarded.DsbxSetOffCamera(true);
	}

	void Unguard()
	{
		if (m_Guarded)
		{
			m_Guarded.SetAllowDamage(m_SavedAllowDamage);
			m_Guarded.DsbxSetOffCamera(false);
		}
		m_Guarded = null;
	}

	// La protección dura lo que dure la conexión con el estudio, haya toma o no.
	void TickGuard(DSBX_Peer peer, float now)
	{
		if (!peer || !peer.m_HasLastOkPoll || peer.IsLeaseExpired(now))
		{
			Unguard();
			return;
		}
		if (m_State == "preparada" || m_State == "armada" || m_State == "rodando")
		{
			Guard(m_Director);
			return;
		}
		if (m_Guarded && m_Guarded.IsAlive() && m_Guarded.GetIdentity())
		{
			return;
		}
		if (now < m_NextLookMs)
		{
			return;
		}
		m_NextLookMs = now + DIRECTOR_LOOK_MS;
		Guard(FindDirector());
	}

	void EndTake(string targetState, string origin)
	{
		if (m_State != "preparada" && m_State != "armada" && m_State != "rodando")
		{
			return;
		}
		if (targetState == "terminada")
		{
			m_TMs = m_DurMs;
		}
		else if (m_State == "rodando")
		{
			float now = NowMs();
			int elapsed = (int)Math.Round(now - m_GoMs);
			if (elapsed < 0)
			{
				elapsed = 0;
			}
			if (elapsed > m_DurMs)
			{
				elapsed = m_DurMs;
			}
			m_TMs = elapsed;
		}
		else
		{
			m_TMs = 0;
		}
		m_State = targetState;
		m_Origin = origin;
		m_Bad.Clear();
		bool stoppedActors = false;
		DSBX_ActorEngine stopEng = DSBX_ActorEngineRegistry.Get();
		if (stopEng && stopEng.IsAvailable())
		{
			int si = 0;
			while (si < m_ActorLids.Count())
			{
				stopEng.Stop(m_ActorLids.Get(si));
				stoppedActors = true;
				si = si + 1;
			}
		}
		if (stoppedActors)
		{
			if (m_TakeSceneGen)
			{
				m_TakeSceneGen.m_Spent = true;
			}
			if (m_TakeWorldGen)
			{
				m_TakeWorldGen.spent = true;
			}
		}
		m_TakeSceneGen = null;
		m_TakeWorldGen = null;
		if (g_Game && m_DirectorIdentity)
		{
			Param4<string, string, string, string> pEnd = new Param4<string, string, string, string>(m_Epoch, m_TakeId, m_State, m_Origin);
			g_Game.RPCSingleParam(null, DSBX_RPC_TAKE_END, pEnd, true, m_DirectorIdentity);
		}
	}

	// DayZ solo manda al cliente lo que hay cerca de su personaje: si está lejos de la escena, la cámara
	// llega y encuadra un campo vacío. Aquí se le acerca, sin meterlo entre los actores.
	void BringDirectorNear(DSBX_Peer peer, DSBX_SceneState st)
	{
		if (!g_Game || !m_Director || !st || !st.m_Checkpoint || m_Director.GetCommand_Vehicle())
		{
			return;
		}
		vector from = m_Director.GetPosition();
		array<vector> spots = new array<vector>();
		int i = 0;
		while (i < st.m_Checkpoint.Count())
		{
			DSBX_CheckpointRow row = st.m_Checkpoint.Get(i);
			if (row && row.m_HasPose)
			{
				spots.Insert(Vector(row.m_XMm * 0.001, 0, row.m_ZMm * 0.001));
			}
			i = i + 1;
		}
		// Los actores no están en el checkpoint: una escena puede tener solo actores.
		foreach (string lid : m_ActorLids)
		{
			if (peer.m_ActorOps && peer.m_ActorOps.m_LidPos.Contains(lid))
			{
				spots.Insert(peer.m_ActorOps.m_LidPos.Get(lid));
			}
		}
		if (spots.Count() == 0)
		{
			return;
		}
		foreach (vector spot : spots)
		{
			float dx = spot[0] - from[0];
			float dz = spot[2] - from[2];
			if (dx * dx + dz * dz <= DIRECTOR_FAR_M * DIRECTOR_FAR_M)
			{
				return;
			}
		}
		vector target = spots.Get(0);
		int k = 0;
		while (k < 8)
		{
			float ang = (315 + k * 45) * Math.DEG2RAD;
			float px = target[0] + Math.Sin(ang) * DIRECTOR_NEAR_M;
			float pz = target[2] + Math.Cos(ang) * DIRECTOR_NEAR_M;
			if (!g_Game.SurfaceIsSea(px, pz) && !g_Game.SurfaceIsPond(px, pz))
			{
				vector to = Vector(px, g_Game.SurfaceY(px, pz), pz);
				m_Director.SetPosition(to);
				peer.Log("director moved from=" + from.ToString() + " to=" + to.ToString());
				return;
			}
			k = k + 1;
		}
	}

	override string Prepare(DSBX_Peer peer, DSBX_Args args)
	{
		if (m_State == "armada" || m_State == "rodando")
		{
			return "busy";
		}
		if (!peer || !args || args.take_id == "" || args.take_id.Length() > 64 || args.dur_ms < 0)
		{
			return "bad_args";
		}

		bool sceneOk = false;
		string matchedDocId = "";
		DSBX_SceneGen matchedSceneGen = null;
		DSBX_SceneState matchedScene = null;
		DSBX_Generation matchedWorldGen = null;
		if (peer.m_Scene && peer.m_Scene.m_Scenes)
		{
			foreach (string docKey, DSBX_SceneState st : peer.m_Scene.m_Scenes)
			{
				if (st && st.m_Generation && st.m_Generation.m_Rev == args.rev && st.m_Generation.m_Hash == args.hash)
				{
					sceneOk = true;
					matchedDocId = docKey;
					matchedSceneGen = st.m_Generation;
					matchedScene = st;
					break;
				}
			}
		}
		if (!sceneOk && peer.m_World && peer.m_World.GetGeneration())
		{
			DSBX_Generation wgen = peer.m_World.GetGeneration();
			if (wgen.rev == args.rev && wgen.hash == args.hash)
			{
				sceneOk = true;
				matchedWorldGen = wgen;
			}
		}
		if (m_State == "preparada")
		{
			EndTake("parada", "web");
		}
		if (sceneOk && ((matchedSceneGen && matchedSceneGen.m_Spent) || (matchedWorldGen && matchedWorldGen.spent)))
		{
			sceneOk = false;
		}
		if (m_TakeId != "")
		{
			m_PrevTakeId = m_TakeId;
			m_PrevHadGo = m_HadGo;
			if (m_HadGo)
			{
				BuildSkewPages(m_PrevSkewPages);
			}
			else
			{
				m_PrevSkewPages.Clear();
			}
		}
		m_TakeId = args.take_id;
		m_Epoch = peer.m_Epoch;
		m_State = "preparada";
		m_Origin = "";
		m_TMs = 0;
		m_DurMs = args.dur_ms;
		m_Bad.Clear();
		m_HadGo = false;
		m_GoMs = 0.0;
		m_GoFrame = 0;
		m_CamLoMs = -1;
		m_CamHiMs = -1;
		m_Director = null;
		m_DirectorIdentity = null;
		m_DirectorUid = "";
		m_ActorLids.Clear();
		m_TakeSceneGen = null;
		m_TakeWorldGen = null;

		if (!sceneOk)
		{
			m_Bad.Insert("scene");
		}

		if (sceneOk && peer.m_ActorOps)
		{
			peer.m_ActorOps.GetLidsForGeneration(matchedDocId, args.rev, args.hash, m_ActorLids);
		}
		bool marksOk = true;
		if (m_ActorLids.Count() > 0)
		{
			DSBX_ActorEngine aEng = DSBX_ActorEngineRegistry.Get();
			if (!aEng || !aEng.IsAvailable())
			{
				marksOk = false;
			}
			else
			{
				int mi = 0;
				while (mi < m_ActorLids.Count())
				{
					string lid = m_ActorLids.Get(mi);
					string stRow = aEng.State(lid);
					if (stRow.Length() == 0 || stRow.Get(0) != "[" || stRow.IndexOf(",null,null,null,null,null,") >= 0)
					{
						marksOk = false;
						break;
					}
					mi = mi + 1;
				}
			}
		}
		if (!marksOk)
		{
			m_Bad.Insert("marks");
		}

		m_Director = FindDirector();
		if (m_Director)
		{
			m_DirectorIdentity = m_Director.GetIdentity();
			m_DirectorUid = m_DirectorIdentity.GetId();
		}
		if (!m_Director || !m_DirectorIdentity)
		{
			m_Bad.Insert("director");
		}
		if (m_Bad.Count() == 0)
		{
			BringDirectorNear(peer, matchedScene);
		}

		if (m_Bad.Count() == 0 && m_ActorLids.Count() > 0)
		{
			m_TakeSceneGen = matchedSceneGen;
			m_TakeWorldGen = matchedWorldGen;
			DSBX_ActorEngine prepEng = DSBX_ActorEngineRegistry.Get();
			int qi = 0;
			while (qi < m_ActorLids.Count())
			{
				string prepRes = prepEng.TakePrepare(m_ActorLids.Get(qi));
				if (prepRes != "")
				{
					int ri = 0;
					while (ri < qi)
					{
						prepEng.Stop(m_ActorLids.Get(ri));
						ri = ri + 1;
					}
					m_Bad.Insert("marks");
					break;
				}
				qi = qi + 1;
			}
		}
		return "";
	}

	override string Arm(DSBX_Peer peer, DSBX_Args args)
	{
		if (!args || args.take_id != m_TakeId || m_State != "preparada" || m_Bad.Count() > 0)
		{
			return "bad_state";
		}
		if (args.cam_hash == "" || m_ReadyEpoch != m_Epoch || m_ReadyTakeId != m_TakeId || m_ReadyCamHash != args.cam_hash)
		{
			return "cam_not_ready";
		}
		Guard(m_Director);
		m_State = "armada";
		return "";
	}

	override string Go(DSBX_Peer peer, DSBX_Args args)
	{
		if (!peer || !args || args.take_id != m_TakeId)
		{
			return "bad_state";
		}
		if (m_State == "rodando")
		{
			return "";
		}
		if (m_State != "armada")
		{
			return "bad_state";
		}
		DSBX_ActorEngine goEng = DSBX_ActorEngineRegistry.Get();
		if (m_ActorLids.Count() > 0)
		{
			if (!goEng || !goEng.IsAvailable())
			{
				EndTake("parada", "web");
				return "actor_lost";
			}
			int vi = 0;
			while (vi < m_ActorLids.Count())
			{
				string vLid = m_ActorLids.Get(vi);
				string vRow = goEng.State(vLid);
				if (vRow.Length() == 0 || vRow.Get(0) != "[" || vRow.IndexOf(",null,null,null,null,null,") >= 0)
				{
					EndTake("parada", "web");
					return "actor_lost";
				}
				vi = vi + 1;
			}
		}
		float goMs = peer.NowMs();
		int goFrame = peer.GetTickFrame();
		if (m_ActorLids.Count() > 0)
		{
			int ai = 0;
			while (ai < m_ActorLids.Count())
			{
				string goRes = goEng.TakeGo(m_ActorLids.Get(ai), goMs);
				if (goRes != "")
				{
					EndTake("parada", "web");
					return "actor_lost";
				}
				ai = ai + 1;
			}
		}
		m_GoMs = goMs;
		m_GoFrame = goFrame;
		m_HadGo = true;
		m_State = "rodando";
		m_TMs = 0;
		if (g_Game && m_DirectorIdentity)
		{
			Param3<string, string, string> pGo = new Param3<string, string, string>(m_Epoch, m_TakeId, m_ReadyCamHash);
			g_Game.RPCSingleParam(null, DSBX_RPC_TAKE_GO, pGo, true, m_DirectorIdentity);
		}
		return "";
	}

	override string Stop(DSBX_Peer peer, DSBX_Args args)
	{
		if (!args || args.take_id == "" || args.take_id != m_TakeId)
		{
			return "unknown_take";
		}
		EndTake("parada", "web");
		return "";
	}

	override string ReadJson()
	{
		int tShow = m_TMs;
		if (m_State == "rodando")
		{
			int elapsed = (int)Math.Round(NowMs() - m_GoMs);
			if (elapsed < 0)
			{
				elapsed = 0;
			}
			if (elapsed > m_DurMs)
			{
				elapsed = m_DurMs;
			}
			tShow = elapsed;
		}
		string badJson = "";
		int bi = 0;
		while (bi < m_Bad.Count())
		{
			if (bi > 0)
			{
				badJson = badJson + ",";
			}
			string bItem = DSBX_Wire.WireText(m_Bad.Get(bi));
			badJson = badJson + bItem;
			bi = bi + 1;
		}
		string tidJson = DSBX_Wire.WireText(m_TakeId);
		string stJson = DSBX_Wire.WireText(m_State);
		string orgJson = DSBX_Wire.WireText(m_Origin);
		string body = "{\"take\":{\"take_id\":" + tidJson;
		body = body + ",\"state\":" + stJson;
		body = body + ",\"origin\":" + orgJson;
		body = body + ",\"t_ms\":" + tShow.ToString();
		body = body + ",\"dur_ms\":" + m_DurMs.ToString();
		body = body + ",\"bad\":[" + badJson + "]}}";
		return body;
	}

	// Una página por cada SKEW_PAGE_ACTORS actores, sin cerrar: SkewPage añade `next` y el cierre.
	void BuildSkewPages(array<string> pages)
	{
		pages.Clear();
		int start = 0;
		while (start == 0 || start < m_ActorLids.Count())
		{
			pages.Insert(BuildSkewPage(start, start + DSBX_Const.SKEW_PAGE_ACTORS));
			start = start + DSBX_Const.SKEW_PAGE_ACTORS;
		}
	}

	string BuildSkewPage(int fromLid, int toLid)
	{
		string actorsJson = "";
		string q4Json = "";
		DSBX_ActorEngine eng = DSBX_ActorEngineRegistry.Get();
		if (eng && eng.IsAvailable())
		{
			JsonSerializer ser = new JsonSerializer();
			string parseErr;
			int i = fromLid;
			while (i < m_ActorLids.Count() && i < toLid)
			{
				string lid = m_ActorLids.Get(i);
				string raw = eng.TakeMarks(lid);
				if (raw != "")
				{
					DSBX_TakeActorMark m = new DSBX_TakeActorMark();
					if (ser.ReadFromString(m, raw, parseErr) && m && m.actor_id != "")
					{
						if (m.kind == "move" || m.kind == "gesture")
						{
							int loA = -1;
							int hiA = -1;
							if (m.lo_ms >= 0 && m.hi_ms >= m.lo_ms && m.hi_ms <= 60000)
							{
								loA = m.lo_ms;
								hiA = m.hi_ms;
							}
							string aidJson = DSBX_Wire.WireText(m.actor_id);
							string kindJson = DSBX_Wire.WireText(m.kind);
							string aItem = "{\"actor_id\":" + aidJson + ",\"kind\":" + kindJson + ",\"lo_ms\":" + loA.ToString() + ",\"hi_ms\":" + hiA.ToString() + "}";
							if (actorsJson != "")
							{
								actorsJson = actorsJson + ",";
							}
							actorsJson = actorsJson + aItem;
						}
						int aw = 0;
						if (m.awake != 0)
						{
							aw = 1;
						}
						int ftoVal = m.fto;
						if (ftoVal < 0)
						{
							ftoVal = 0;
						}
						int ha = 0;
						if (m.halt != 0)
						{
							ha = 1;
						}
						string qAidJson = DSBX_Wire.WireText(m.actor_id);
						string qItem = "{\"actor_id\":" + qAidJson + ",\"awake\":" + aw.ToString() + ",\"fto\":" + ftoVal.ToString() + ",\"halt\":" + ha.ToString() + "}";
						if (q4Json != "")
						{
							q4Json = q4Json + ",";
						}
						q4Json = q4Json + qItem;
					}
				}
				i = i + 1;
			}
		}
		int camLoOut = -1;
		int camHiOut = -1;
		if (m_CamLoMs >= 0 && m_CamHiMs >= m_CamLoMs && m_CamHiMs <= 60000)
		{
			camLoOut = m_CamLoMs;
			camHiOut = m_CamHiMs;
		}
		string tidJson = DSBX_Wire.WireText(m_TakeId);
		string body = "{\"skew\":{\"take_id\":" + tidJson;
		body = body + ",\"cam_lo_ms\":" + camLoOut.ToString();
		body = body + ",\"cam_hi_ms\":" + camHiOut.ToString();
		body = body + ",\"actors\":[" + actorsJson + "]";
		body = body + ",\"q4\":[" + q4Json + "]";
		return body;
	}

	// Página `pg` (1 es la primera) con el número de la siguiente en `next`, 0 si es la última.
	string SkewPage(array<string> pages, int pg, out string rejectReason)
	{
		if (pg < 1 || pg > pages.Count())
		{
			rejectReason = "bad_args";
			return "";
		}
		int next = 0;
		if (pg < pages.Count())
		{
			next = pg + 1;
		}
		rejectReason = "";
		string body = pages.Get(pg - 1);
		return body + ",\"next\":" + next.ToString() + "}}";
	}

	override string SkewJson(DSBX_Args args, out string rejectReason)
	{
		if (!args || args.take_id == "")
		{
			rejectReason = "unknown_take";
			return "";
		}
		if (args.take_id == m_TakeId)
		{
			if (!m_HadGo)
			{
				rejectReason = "no_go";
				return "";
			}
			array<string> pages = new array<string>();
			BuildSkewPages(pages);
			return SkewPage(pages, args.pg, rejectReason);
		}
		if (m_PrevTakeId != "" && args.take_id == m_PrevTakeId)
		{
			if (!m_PrevHadGo)
			{
				rejectReason = "no_go";
				return "";
			}
			return SkewPage(m_PrevSkewPages, args.pg, rejectReason);
		}
		rejectReason = "unknown_take";
		return "";
	}

	override void OnRpc(PlayerIdentity sender, int rpcType, ParamsReadContext ctx)
	{
		if (!ctx)
		{
			return;
		}
		if (rpcType == DSBX_RPC_TAKE_READY)
		{
			Param3<string, string, string> pR = new Param3<string, string, string>("", "", "");
			if (!ctx.Read(pR))
			{
				return;
			}
			m_ReadyEpoch = pR.param1;
			m_ReadyTakeId = pR.param2;
			m_ReadyCamHash = pR.param3;
			return;
		}
		if (rpcType == DSBX_RPC_TAKE_CAM_ACK)
		{
			Param4<string, string, int, int> pCam = new Param4<string, string, int, int>("", "", 0, 0);
			if (!ctx.Read(pCam))
			{
				return;
			}
			if (!sender || m_DirectorUid == "" || sender.GetId() != m_DirectorUid)
			{
				return;
			}
			if (!m_HadGo || pCam.param1 != m_Epoch || pCam.param2 != m_TakeId)
			{
				return;
			}
			if (m_CamLoMs != -1 || m_CamHiMs != -1)
			{
				return;
			}
			float sAck = NowMs();
			int d1 = pCam.param3;
			int d2 = pCam.param4;
			int camLo = d1;
			int camHi = (int)Math.Round(sAck - m_GoMs) - d2;
			if (camLo >= 0 && camHi >= camLo && camHi <= 60000)
			{
				m_CamLoMs = camLo;
				m_CamHiMs = camHi;
			}
			else
			{
				m_CamLoMs = -1;
				m_CamHiMs = -1;
			}
			return;
		}
		if (rpcType == DSBX_RPC_TAKE_STOP_KEY)
		{
			Param2<string, string> pSk = new Param2<string, string>("", "");
			if (!ctx.Read(pSk))
			{
				return;
			}
			if (!sender || m_DirectorUid == "" || sender.GetId() != m_DirectorUid)
			{
				return;
			}
			if (pSk.param1 != m_Epoch || pSk.param2 != m_TakeId)
			{
				return;
			}
			if (m_State == "preparada" || m_State == "armada" || m_State == "rodando")
			{
				EndTake("parada", "juego");
			}
			if (m_State == "parada" || m_State == "terminada")
			{
				if (g_Game)
				{
					Param4<string, string, string, string> pAck = new Param4<string, string, string, string>(m_Epoch, m_TakeId, m_State, m_Origin);
					g_Game.RPCSingleParam(null, DSBX_RPC_TAKE_STOP_ACK, pAck, true, sender);
				}
			}
		}
	}

	override void Tick(float timeslice)
	{
		float now = NowMs();
		if (m_State == "rodando")
		{
			int elapsed = (int)Math.Round(now - m_GoMs);
			if (elapsed >= m_DurMs)
			{
				EndTake("terminada", "");
				return;
			}
			if (elapsed < 0)
			{
				elapsed = 0;
			}
			m_TMs = elapsed;
		}
		DSBX_Peer peer = DSBX_Peer.s_ServerPeer;
		if (m_State == "preparada" || m_State == "armada" || m_State == "rodando")
		{
			if (peer && peer.IsLeaseExpired(now))
			{
				EndTake("parada", "hombre_muerto");
			}
		}
		TickGuard(peer, now);
	}

	override void Shutdown()
	{
		EndTake("parada", "hombre_muerto");
		Unguard();
	}
}

modded class MissionServer
{
	override void OnMissionStart()
	{
		super.OnMissionStart();
		DSBX_TakeEngineRegistry.RegisterServer(new DSBX_TakeServer());
	}

	override void OnMissionFinish()
	{
		DSBX_TakeEngineRegistry.GetServer().Shutdown();
		super.OnMissionFinish();
	}

	override void OnUpdate(float timeslice)
	{
		super.OnUpdate(timeslice);
		DSBX_TakeEngineRegistry.GetServer().Tick(timeslice);
	}
}
