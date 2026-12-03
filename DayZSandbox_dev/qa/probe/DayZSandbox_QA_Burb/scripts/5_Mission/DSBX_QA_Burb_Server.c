// Sonda QA de servidor para S-burbuja (plans/2026-12-01-s-burbuja-brief.md).
// Crea los 6 marcadores (Barrel_Red + Fireplace) en linea recta desde P0
// hacia el este y el marcador borrado de N1, manda sus ids de red al
// cliente por RPC propio hasta que el cliente confirma, registra la
// posicion del cuerpo cada 500 ms (N3) y comprueba que los 12 objetos
// siguen vivos en el servidor antes de cada parada y al final.
// Prefijo unico [DSBX_BURB_S]; tick_ms = GetTickTime()*1000 del servidor,
// que el runner ancla a su reloj monotonico por la hora de llegada.
// RPC propios (fuera de 26102701 y del bloque 26102800..26102889 de
// qa/probe/DayZSandbox_QA): 26102900 setup, 26102901 acuse, 26102902 begin.
// Geometria compartida con el cliente y con qa/live/burb_partida.py:
// P0=(2800, SurfaceY, 9900), rumbo este (+X), d en {500..5000}.

const int DSBX_BURB_RPC_SETUP = 26102900;
const int DSBX_BURB_RPC_ACK = 26102901;
const int DSBX_BURB_RPC_BEGIN = 26102902;

class DSBX_QA_Burb_ServerProbe : Managed
{
	static ref DSBX_QA_Burb_ServerProbe s_Instance;
	bool m_Created;
	bool m_DeletedDone;
	bool m_Acked;
	int m_AckCount;
	int m_LastSendTickMs;
	int m_LastBodyTickMs;
	int m_LastCheckTickMs;
	int m_CreatedTickMs;
	int m_DeletedTickMs;
	ref array<int> m_BarrelLo;
	ref array<int> m_BarrelHi;
	ref array<int> m_FireLo;
	ref array<int> m_FireHi;
	ref array<vector> m_MarkerPos;
	vector m_P0;

	void DSBX_QA_Burb_ServerProbe()
	{
		s_Instance = this;
		m_Created = false;
		m_DeletedDone = false;
		m_Acked = false;
		m_AckCount = 0;
		m_LastSendTickMs = -10000;
		m_LastBodyTickMs = -10000;
		m_LastCheckTickMs = -10000;
		m_CreatedTickMs = 0;
		m_DeletedTickMs = 0;
		m_BarrelLo = new array<int>();
		m_BarrelHi = new array<int>();
		m_FireLo = new array<int>();
		m_FireHi = new array<int>();
		m_MarkerPos = new array<vector>();
		m_P0 = vector.Zero;
		DayZGame.Event_OnRPC.Insert(DSBX_QA_Burb_ServerProbe.OnAnyRpc);
	}

	void Shutdown()
	{
		DayZGame.Event_OnRPC.Remove(DSBX_QA_Burb_ServerProbe.OnAnyRpc);
		if (s_Instance == this)
		{
			s_Instance = null;
		}
	}

	static void OnAnyRpc(PlayerIdentity sender, Object target, int rpc_type, ParamsReadContext ctx)
	{
		if (rpc_type != DSBX_BURB_RPC_ACK)
		{
			return;
		}
		if (!s_Instance)
		{
			return;
		}
		int count = 0;
		if (!ctx.Read(count))
		{
			return;
		}
		s_Instance.m_AckCount = count;
		if (count >= 8)
		{
			s_Instance.m_Acked = true;
		}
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

	string MarkerIdAt(int idx)
	{
		string mid = "m_500";
		if (idx == 1)
		{
			mid = "m_1000";
		}
		if (idx == 2)
		{
			mid = "m_1500";
		}
		if (idx == 3)
		{
			mid = "m_2000";
		}
		if (idx == 4)
		{
			mid = "m_3000";
		}
		if (idx == 5)
		{
			mid = "m_5000";
		}
		return mid;
	}

	PlayerBase FindPlayer()
	{
		PlayerBase result = null;
		array<Man> players = new array<Man>();
		if (g_Game)
		{
			g_Game.GetPlayers(players);
		}
		int i = 0;
		while (i < players.Count())
		{
			PlayerBase pb = PlayerBase.Cast(players.Get(i));
			if (pb && pb.IsAlive() && pb.GetIdentity())
			{
				result = pb;
				i = players.Count();
			}
			else
			{
				i = i + 1;
			}
		}
		return result;
	}

	Object CreateMarker(string kind, vector pos)
	{
		Object made = g_Game.CreateObjectEx(kind, pos, 29361188, RF_DEFAULT);
		if (made)
		{
			made.SetPosition(pos);
			EntityAI ent = EntityAI.Cast(made);
			if (ent)
			{
				ent.SetLifetimeMax(604800.0);
				ent.SetLifetime(604800.0);
			}
		}
		return made;
	}

	void CreateAll(PlayerBase player)
	{
		float p0x = 2800.0;
		float p0z = 9900.0;
		float p0y = g_Game.SurfaceY(p0x, p0z);
		m_P0 = Vector(p0x, p0y, p0z);
		m_CreatedTickMs = TickMs();
		int idx = 0;
		// Las ranuras 0-5 son los marcadores, la 6 el borrado de N1 y la 7 el control positivo: junto al jugador, tiene que
		// existir en el cliente. Sin el, "no existe" podria ser un instrumento ciego (partida del 2026-12-03 12:30).
		vector near = player.GetPosition();
		while (idx < 8)
		{
			float d = DistAt(idx);
			if (idx == 6)
			{
				d = 500.0;
			}
			float mx = p0x + d;
			float mz = p0z;
			if (idx == 7)
			{
				mx = near[0] + 15.0;
				mz = near[2];
			}
			float my = g_Game.SurfaceY(mx, mz);
			vector mpos = Vector(mx, my, mz);
			m_MarkerPos.Insert(mpos);
			vector fpos = Vector(mx, my, mz + 2.0);
			Object barrel = CreateMarker("Barrel_Red", mpos);
			Object fire = CreateMarker("Fireplace", fpos);
			int blo = 0;
			int bhi = 0;
			int flo = 0;
			int fhi = 0;
			if (barrel)
			{
				barrel.GetNetworkID(blo, bhi);
			}
			if (fire)
			{
				fire.GetNetworkID(flo, fhi);
			}
			m_BarrelLo.Insert(blo);
			m_BarrelHi.Insert(bhi);
			m_FireLo.Insert(flo);
			m_FireHi.Insert(fhi);
			if (idx == 6)
			{
				if (barrel)
				{
					g_Game.ObjectDelete(barrel);
				}
				if (fire)
				{
					g_Game.ObjectDelete(fire);
				}
				m_DeletedDone = true;
				m_DeletedTickMs = TickMs();
			}
			idx = idx + 1;
		}
		m_Created = true;
		string line = "[DSBX_BURB_S] kind=setup tick_ms=" + TickMs().ToString();
		line = line + " p0=" + Vec3(m_P0);
		line = line + " t_created_ms=" + m_CreatedTickMs.ToString();
		line = line + " t_deleted_ms=" + m_DeletedTickMs.ToString();
		int j = 0;
		while (j < 8)
		{
			string mid = MarkerIdAt(j);
			if (j == 6)
			{
				mid = "n1_deleted";
			}
			if (j == 7)
			{
				mid = "control";
			}
			line = line + " " + mid + "=" + m_BarrelLo.Get(j).ToString();
			line = line + "," + m_BarrelHi.Get(j).ToString();
			line = line + "," + m_FireLo.Get(j).ToString();
			line = line + "," + m_FireHi.Get(j).ToString();
			line = line + " pos=" + Vec3(m_MarkerPos.Get(j));
			j = j + 1;
		}
		Print("" + line);
	}

	void SendSetup(PlayerBase player)
	{
		int slot = 0;
		while (slot < 8)
		{
			ScriptRPC rpc = new ScriptRPC();
			rpc.Write(slot);
			rpc.Write(m_BarrelLo.Get(slot));
			rpc.Write(m_BarrelHi.Get(slot));
			rpc.Write(m_FireLo.Get(slot));
			rpc.Write(m_FireHi.Get(slot));
			rpc.Send(null, DSBX_BURB_RPC_SETUP, true, player.GetIdentity());
			slot = slot + 1;
		}
		ScriptRPC beginRpc = new ScriptRPC();
		beginRpc.Write(8);
		beginRpc.Send(null, DSBX_BURB_RPC_BEGIN, true, player.GetIdentity());
	}

	void CheckAlive()
	{
		int slot = 0;
		while (slot < 6)
		{
			Object bObj = g_Game.GetObjectByNetworkId(m_BarrelLo.Get(slot), m_BarrelHi.Get(slot));
			Object fObj = g_Game.GetObjectByNetworkId(m_FireLo.Get(slot), m_FireHi.Get(slot));
			if (!bObj || !fObj)
			{
				string miss = "[DSBX_BURB_S] kind=server_missing tick_ms=" + TickMs().ToString();
				miss = miss + " marker=" + MarkerIdAt(slot);
				Print("" + miss);
			}
			slot = slot + 1;
		}
		string okLine = "[DSBX_BURB_S] kind=check tick_ms=" + TickMs().ToString();
		Print("" + okLine);
	}

	void Tick()
	{
		PlayerBase player = FindPlayer();
		if (!player)
		{
			return;
		}
		if (!m_Created)
		{
			player.SetAllowDamage(false);
			CreateAll(player);
		}
		int nowMs = TickMs();
		if (!m_Acked && (nowMs - m_LastSendTickMs) >= 1000)
		{
			m_LastSendTickMs = nowMs;
			SendSetup(player);
		}
		if ((nowMs - m_LastBodyTickMs) >= 500)
		{
			m_LastBodyTickMs = nowMs;
			string bodyLine = "[DSBX_BURB_S] kind=body tick_ms=" + nowMs.ToString();
			bodyLine = bodyLine + " pos=" + Vec3(player.GetPosition());
			Print("" + bodyLine);
		}
		if ((nowMs - m_LastCheckTickMs) >= 5000)
		{
			m_LastCheckTickMs = nowMs;
			CheckAlive();
		}
	}
}

modded class MissionServer
{
	ref DSBX_QA_Burb_ServerProbe m_DsbxBurbServerProbe;

	override void OnMissionStart()
	{
		super.OnMissionStart();
		m_DsbxBurbServerProbe = new DSBX_QA_Burb_ServerProbe();
	}

	override void OnUpdate(float timeslice)
	{
		super.OnUpdate(timeslice);
		if (m_DsbxBurbServerProbe)
		{
			m_DsbxBurbServerProbe.Tick();
		}
	}

	override void OnMissionFinish()
	{
		if (m_DsbxBurbServerProbe)
		{
			m_DsbxBurbServerProbe.Shutdown();
		}
		m_DsbxBurbServerProbe = null;
		super.OnMissionFinish();
	}
}
