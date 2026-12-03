// Sonda QA de cliente para S-burbuja (plans/2026-12-01-s-burbuja-brief.md).
// Espera 10 s estables en el mundo (jugador vivo, sin carga y sin menu),
// recibe los 14 ids de red por RPC 26102900/26102902 y los confirma con
// 26102901. Recorre H0 y H1 x 6 distancias con una staticcamera a 30 m
// sobre cada marcador (20 s por parada), muestrea cada 250 ms con
// GetObjectByNetworkId y, solo en H1, llama a
// GetGame().UpdateSpectatorPosition(camPos) cada 500 ms (game.c:382-385).
// Tras H1 a 5 km, si con H0 el marcador de 5 km no era visible, mantiene
// la camara quieta 31 s sin llamar a UpdateSpectatorPosition (N2).
// Al soltar la camara vuelve a seleccionar al jugador
// (GetGame().SelectPlayer(null, player), como DSBX_CamClient.DestroyCam).
// Prefijo unico [DSBX_BURB_C]; tick_ms = GetTickTime()*1000 del cliente,
// que el runner ancla a su reloj monotonico por la hora de llegada.

class DSBX_QA_Burb_ClientProbe : Managed
{
	static ref DSBX_QA_Burb_ClientProbe s_Instance;
	int m_State;
	int m_StableSinceMs;
	int m_LastInWorldMs;
	bool m_HadStable;
	int m_SlotCount;
	ref array<int> m_BarrelLo;
	ref array<int> m_BarrelHi;
	ref array<int> m_FireLo;
	ref array<int> m_FireHi;
	int m_StopIdx;
	int m_StopStartMs;
	int m_LastSampleMs;
	int m_LastSpecMs;
	bool m_H0FiveVisible;
	int m_TailCount;
	int m_N2StartMs;
	int m_LastN2SampleMs;
	int m_ControlStartMs;
	Camera m_Cam;
	vector m_CamPos;
	vector m_MarkerPos;

	void DSBX_QA_Burb_ClientProbe()
	{
		s_Instance = this;
		m_State = 0;
		m_StableSinceMs = -1;
		m_LastInWorldMs = 0;
		m_HadStable = false;
		m_SlotCount = 0;
		m_BarrelLo = new array<int>();
		m_BarrelHi = new array<int>();
		m_FireLo = new array<int>();
		m_FireHi = new array<int>();
		int i = 0;
		while (i < 8)
		{
			m_BarrelLo.Insert(0);
			m_BarrelHi.Insert(0);
			m_FireLo.Insert(0);
			m_FireHi.Insert(0);
			i = i + 1;
		}
		m_StopIdx = 0;
		m_StopStartMs = 0;
		m_LastSampleMs = -10000;
		m_LastSpecMs = -10000;
		m_H0FiveVisible = false;
		m_TailCount = 0;
		m_N2StartMs = 0;
		m_LastN2SampleMs = -10000;
		m_ControlStartMs = -1;
		m_Cam = null;
		m_CamPos = vector.Zero;
		m_MarkerPos = vector.Zero;
		DayZGame.Event_OnRPC.Insert(DSBX_QA_Burb_ClientProbe.OnAnyRpc);
	}

	void Shutdown()
	{
		DayZGame.Event_OnRPC.Remove(DSBX_QA_Burb_ClientProbe.OnAnyRpc);
		if (s_Instance == this)
		{
			s_Instance = null;
		}
	}

	static void OnAnyRpc(PlayerIdentity sender, Object target, int rpc_type, ParamsReadContext ctx)
	{
		if (!s_Instance)
		{
			return;
		}
		if (rpc_type == 26102900)
		{
			s_Instance.HandleSetup(ctx);
			return;
		}
		if (rpc_type == 26102902)
		{
			s_Instance.HandleBegin(ctx);
			return;
		}
	}

	void HandleSetup(ParamsReadContext ctx)
	{
		int slot = 0;
		int blo = 0;
		int bhi = 0;
		int flo = 0;
		int fhi = 0;
		if (!ctx.Read(slot))
		{
			return;
		}
		if (!ctx.Read(blo))
		{
			return;
		}
		if (!ctx.Read(bhi))
		{
			return;
		}
		if (!ctx.Read(flo))
		{
			return;
		}
		if (!ctx.Read(fhi))
		{
			return;
		}
		if (slot < 0 || slot > 7)
		{
			return;
		}
		if (m_BarrelLo.Get(slot) == 0 && m_BarrelHi.Get(slot) == 0)
		{
			m_SlotCount = m_SlotCount + 1;
		}
		m_BarrelLo.Set(slot, blo);
		m_BarrelHi.Set(slot, bhi);
		m_FireLo.Set(slot, flo);
		m_FireHi.Set(slot, fhi);
		SendAck();
	}

	void HandleBegin(ParamsReadContext ctx)
	{
		int total = 0;
		if (!ctx.Read(total))
		{
			return;
		}
		SendAck();
	}

	void SendAck()
	{
		ScriptRPC rpc = new ScriptRPC();
		rpc.Write(m_SlotCount);
		rpc.Send(null, 26102901, true, null);
	}

	int TickMs()
	{
		int result = 0;
		if (g_Game)
		{
			result = Math.Floor(g_Game.GetTickTime() * 1000.0);
		}
		return result;
	}

	string Vec3(vector v)
	{
		string s = v[0].ToString();
		s = s + "," + v[1].ToString();
		s = s + "," + v[2].ToString();
		return s;
	}

	float DistAt(int idx)
	{
		float d = 500.0;
		if (idx == 1)
		{
			d = 1000.0;
		}
		if (idx == 2)
		{
			d = 1500.0;
		}
		if (idx == 3)
		{
			d = 2000.0;
		}
		if (idx == 4)
		{
			d = 3000.0;
		}
		if (idx == 5)
		{
			d = 5000.0;
		}
		return d;
	}

	string MarkerIdAt(int slot)
	{
		string mid = "m_500";
		if (slot == 1)
		{
			mid = "m_1000";
		}
		if (slot == 2)
		{
			mid = "m_1500";
		}
		if (slot == 3)
		{
			mid = "m_2000";
		}
		if (slot == 4)
		{
			mid = "m_3000";
		}
		if (slot == 5)
		{
			mid = "m_5000";
		}
		if (slot == 6)
		{
			mid = "n1_deleted";
		}
		return mid;
	}

	string StopId()
	{
		string hyp = "H0";
		if (m_StopIdx >= 6)
		{
			hyp = "H1";
		}
		int slot = m_StopIdx;
		if (slot >= 6)
		{
			slot = slot - 6;
		}
		string sid = hyp + "_500";
		if (slot == 1)
		{
			sid = hyp + "_1000";
		}
		if (slot == 2)
		{
			sid = hyp + "_1500";
		}
		if (slot == 3)
		{
			sid = hyp + "_2000";
		}
		if (slot == 4)
		{
			sid = hyp + "_3000";
		}
		if (slot == 5)
		{
			sid = hyp + "_5000";
		}
		return sid;
	}

	int StopSlot()
	{
		int slot = m_StopIdx;
		if (slot >= 6)
		{
			slot = slot - 6;
		}
		return slot;
	}

	bool InWorldStable(MissionGameplay mg)
	{
		bool ok = false;
		if (g_Game && g_Game.GetPlayer() && !g_Game.IsLoading())
		{
			PlayerBase pb = PlayerBase.Cast(g_Game.GetPlayer());
			if (pb && pb.IsAlive())
			{
				ok = true;
			}
		}
		if (ok && g_Game.GetUIManager() && g_Game.GetUIManager().GetMenu())
		{
			ok = false;
		}
		int nowMs = TickMs();
		if (!ok)
		{
			m_StableSinceMs = -1;
			return false;
		}
		if (m_StableSinceMs < 0)
		{
			m_StableSinceMs = nowMs;
		}
		m_LastInWorldMs = nowMs;
		if ((nowMs - m_StableSinceMs) >= 10000)
		{
			return true;
		}
		return false;
	}

	void MoveCamera(vector camPos, vector targetPos)
	{
		if (!m_Cam)
		{
			m_Cam = Camera.Cast(g_Game.CreateObject("staticcamera", camPos, true));
		}
		if (!m_Cam)
		{
			return;
		}
		vector dir = targetPos - camPos;
		dir.Normalize();
		float yawDeg = Math.Atan2(dir[0], dir[2]) * 57.2957795;
		float pitchDeg = Math.Asin(dir[1]) * 57.2957795;
		vector ypr = Vector(yawDeg, pitchDeg, 0.0);
		vector rot[3];
		Math3D.YawPitchRollMatrix(ypr, rot);
		vector mat4[4];
		mat4[0] = rot[0];
		mat4[1] = rot[1];
		mat4[2] = rot[2];
		mat4[3] = camPos;
		m_Cam.SetTransform(mat4);
		m_Cam.SetActive(true);
	}

	void ReleaseCamera()
	{
		if (m_Cam)
		{
			m_Cam.SetActive(false);
			g_Game.ObjectDelete(m_Cam);
			m_Cam = null;
			PlayerBase viewer = PlayerBase.Cast(g_Game.GetPlayer());
			if (viewer)
			{
				g_Game.SelectPlayer(null, viewer);
			}
		}
	}

	void StartStop()
	{
		int slot = StopSlot();
		float mx = 2800.0 + DistAt(slot);
		float mz = 9900.0;
		float my = g_Game.SurfaceY(mx, mz);
		m_MarkerPos = Vector(mx, my, mz);
		m_CamPos = Vector(mx, my + 30.0, mz);
		MoveCamera(m_CamPos, m_MarkerPos);
		m_StopStartMs = TickMs();
		m_LastSampleMs = -10000;
		m_LastSpecMs = -10000;
		m_TailCount = 0;
		string line = "[DSBX_BURB_C] kind=arrive tick_ms=" + m_StopStartMs.ToString();
		line = line + " stop=" + StopId();
		line = line + " marker=" + MarkerIdAt(slot);
		line = line + " cam=" + Vec3(m_CamPos);
		line = line + " mpos=" + Vec3(m_MarkerPos);
		Print("" + line);
	}

	void EmitSample(string phase, int slot)
	{
		int blo = m_BarrelLo.Get(slot);
		int bhi = m_BarrelHi.Get(slot);
		int flo = m_FireLo.Get(slot);
		int fhi = m_FireHi.Get(slot);
		int bex = 0;
		int fex = 0;
		if (g_Game.GetObjectByNetworkId(blo, bhi))
		{
			bex = 1;
		}
		if (g_Game.GetObjectByNetworkId(flo, fhi))
		{
			fex = 1;
		}
		int dblo = m_BarrelLo.Get(6);
		int dbhi = m_BarrelHi.Get(6);
		int dflo = m_FireLo.Get(6);
		int dfhi = m_FireHi.Get(6);
		int dbex = 0;
		int dfex = 0;
		if (g_Game.GetObjectByNetworkId(dblo, dbhi))
		{
			dbex = 1;
		}
		if (g_Game.GetObjectByNetworkId(dflo, dfhi))
		{
			dfex = 1;
		}
		string line = "[DSBX_BURB_C] kind=sample tick_ms=" + TickMs().ToString();
		line = line + " phase=" + phase;
		line = line + " marker=" + MarkerIdAt(slot);
		line = line + " b=" + bex.ToString();
		line = line + " f=" + fex.ToString();
		line = line + " db=" + dbex.ToString();
		line = line + " df=" + dfex.ToString();
		line = line + " bid=" + blo.ToString() + "," + bhi.ToString();
		line = line + " fid=" + flo.ToString() + "," + fhi.ToString();
		line = line + " dbid=" + dblo.ToString() + "," + dbhi.ToString();
		line = line + " dfid=" + dflo.ToString() + "," + dfhi.ToString();
		Print("" + line);
		if (phase != "n2_hold" && bex == 1 && fex == 1)
		{
			m_TailCount = m_TailCount + 1;
		}
		else
		{
			if (phase != "n2_hold")
			{
				m_TailCount = 0;
			}
		}
	}

	// Control positivo: el barril y la hoguera que hay a 15 m del jugador tienen que existir aqui. Espera 10 s como mucho.
	bool ControlDone()
	{
		int nowMs = TickMs();
		if (m_ControlStartMs < 0)
		{
			m_ControlStartMs = nowMs;
		}
		int seen = 0;
		if (g_Game.GetObjectByNetworkId(m_BarrelLo.Get(7), m_BarrelHi.Get(7)) && g_Game.GetObjectByNetworkId(m_FireLo.Get(7), m_FireHi.Get(7)))
		{
			seen = 1;
		}
		if (seen == 0 && (nowMs - m_ControlStartMs) < 10000)
		{
			return false;
		}
		string line = "[DSBX_BURB_C] kind=control tick_ms=" + nowMs.ToString();
		line = line + " seen=" + seen.ToString();
		Print("" + line);
		return true;
	}

	void EmitSpectator()
	{
		g_Game.UpdateSpectatorPosition(m_CamPos);
		string line = "[DSBX_BURB_C] kind=spectator tick_ms=" + TickMs().ToString();
		line = line + " phase=" + StopId();
		line = line + " pos=" + Vec3(m_CamPos);
		Print("" + line);
	}

	void TickFrame(MissionGameplay mg)
	{
		if (m_State == 0)
		{
			if (InWorldStable(mg))
			{
				m_State = 1;
				string hello = "[DSBX_BURB_C] kind=stable tick_ms=" + TickMs().ToString();
				Print("" + hello);
			}
			return;
		}
		if (m_State == 1)
		{
			if (m_SlotCount >= 8 && ControlDone())
			{
				m_State = 2;
				m_StopIdx = 0;
				StartStop();
			}
			return;
		}
		if (m_State == 2)
		{
			int nowMs = TickMs();
			int elapsed = nowMs - m_StopStartMs;
			if ((nowMs - m_LastSampleMs) >= 250)
			{
				m_LastSampleMs = nowMs;
				EmitSample(StopId(), StopSlot());
			}
			if (m_StopIdx >= 6 && (nowMs - m_LastSpecMs) >= 500)
			{
				m_LastSpecMs = nowMs;
				EmitSpectator();
			}
			if (elapsed >= 20000)
			{
				if (m_StopIdx == 5 && m_TailCount >= 4)
				{
					m_H0FiveVisible = true;
				}
				string endLine = "[DSBX_BURB_C] kind=stop_end tick_ms=" + nowMs.ToString();
				endLine = endLine + " stop=" + StopId();
				Print("" + endLine);
				m_StopIdx = m_StopIdx + 1;
				if (m_StopIdx < 12)
				{
					StartStop();
				}
				else
				{
					if (m_H0FiveVisible)
					{
						m_State = 4;
						ReleaseCamera();
						string doneSkip = "[DSBX_BURB_C] kind=done tick_ms=" + TickMs().ToString();
						doneSkip = doneSkip + " n2=skip";
						Print("" + doneSkip);
					}
					else
					{
						m_State = 3;
						m_N2StartMs = TickMs();
						m_LastN2SampleMs = -10000;
						string n2Line = "[DSBX_BURB_C] kind=n2_start tick_ms=" + m_N2StartMs.ToString();
						n2Line = n2Line + " cam=" + Vec3(m_CamPos);
						Print("" + n2Line);
					}
				}
			}
			return;
		}
		if (m_State == 3)
		{
			int nowN2 = TickMs();
			if ((nowN2 - m_LastN2SampleMs) >= 250)
			{
				m_LastN2SampleMs = nowN2;
				EmitSample("n2_hold", 5);
			}
			if ((nowN2 - m_N2StartMs) >= 31000)
			{
				string n2End = "[DSBX_BURB_C] kind=n2_end tick_ms=" + nowN2.ToString();
				Print("" + n2End);
				m_State = 4;
				ReleaseCamera();
				string doneLine = "[DSBX_BURB_C] kind=done tick_ms=" + TickMs().ToString();
				doneLine = doneLine + " n2=done";
				Print("" + doneLine);
			}
			return;
		}
	}
}

modded class MissionGameplay
{
	ref DSBX_QA_Burb_ClientProbe m_DsbxBurbClientProbe;

	override void OnMissionStart()
	{
		super.OnMissionStart();
		m_DsbxBurbClientProbe = new DSBX_QA_Burb_ClientProbe();
	}

	override void OnUpdate(float timeslice)
	{
		super.OnUpdate(timeslice);
		if (m_DsbxBurbClientProbe)
		{
			m_DsbxBurbClientProbe.TickFrame(this);
		}
	}

	override void OnMissionFinish()
	{
		if (m_DsbxBurbClientProbe)
		{
			m_DsbxBurbClientProbe.Shutdown();
		}
		m_DsbxBurbClientProbe = null;
		super.OnMissionFinish();
	}
}
