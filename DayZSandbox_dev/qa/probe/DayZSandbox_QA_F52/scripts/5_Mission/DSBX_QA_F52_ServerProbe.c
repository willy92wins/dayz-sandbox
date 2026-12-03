// Sonda QA de servidor para la partida F5.2 (qa/F52_EVIDENCIA.md §0.2, §7.1).
// Solo lectura: no llama a Prepare/Arm/Go/Stop ni toca estado del juego.
// En MissionServer.OnUpdate lee el estado real con el metodo publico
// DSBX_TakeEngineRegistry.GetServer().ReadJson()
// (DayZSandbox/scripts/3_Game/DSBX_TakeEngine.c:18 y
// DayZSandbox/scripts/5_Mission/DSBX_TakeServer.c:411-449) y emite:
//   [DSBX_QA_TAKE] kind=take tick_ms=<int> read=<JSON de ReadJson()>
//   [DSBX_QA_TAKE] kind=damage tick_ms=<int> uid=<uid> allow_damage=<0|1> take_id=<id> state=<state>
//   [DSBX_QA_TAKE] kind=fto tick_ms=<int> take_id=<id> before=<int> after=<int>
// El permiso de daño real es PlayerBase.GetAllowDamage() sobre el primer
// jugador vivo con identidad (el director que el producto busca en
// DSBX_TakeServer.c:268-285; Arm lo guarda y lo baja en :327-332 y
// EndTake lo restaura en :130-134).
// eAIBase.s_eAI_FTO (DayZSandbox_Expansion/scripts/4_World/DSBX_ExpEngine.c:714-720
// lo guarda y lo baja a 0; :629-636 lo restaura): la sonda recuerda el
// ultimo valor visto sin toma viva (before) y lo compara con el valor al
// llegar el estado terminal de esa misma toma (after).

class DSBX_QA_F52_ServerProbe : Managed
{
	string m_LastRead;
	string m_LastDamageKey;
	int m_LastDamageTickMs;
	string m_LastTakeKey;
	int m_LastTakeTickMs;
	int m_FtoOutside;
	string m_FtoTakeId;
	int m_FtoBefore;
	bool m_FtoEmitted;

	void DSBX_QA_F52_ServerProbe()
	{
		m_LastRead = "";
		m_LastDamageKey = "";
		m_LastDamageTickMs = -1000;
		m_LastTakeKey = "";
		m_LastTakeTickMs = -1000;
		m_FtoOutside = 0;
		m_FtoTakeId = "";
		m_FtoBefore = 0;
		m_FtoEmitted = true;
	}

	int TickMs()
	{
		int result = 0;
		if (g_Game)
		{
			result = (int)(g_Game.GetTickTime() * 1000.0);
		}
		return result;
	}

	int CurrentFto()
	{
		int result = eAIBase.s_eAI_FTO;
		return result;
	}

	string ExtractText(string json, string marker)
	{
		string result = "";
		int pos = json.IndexOf(marker);
		if (pos >= 0)
		{
			int start = pos + marker.Length();
			int end = json.IndexOfFrom(start, "\"");
			if (end > start)
			{
				result = json.Substring(start, end - start);
			}
		}
		return result;
	}

	void EmitDamage(string takeId, string state, string origin)
	{
		array<Man> players = new array<Man>();
		if (g_Game)
		{
			g_Game.GetPlayers(players);
		}
		PlayerBase director = null;
		int pi = 0;
		while (pi < players.Count())
		{
			PlayerBase pb = PlayerBase.Cast(players.Get(pi));
			if (pb && pb.IsAlive() && pb.GetIdentity())
			{
				director = pb;
				pi = players.Count();
			}
			else
			{
				pi = pi + 1;
			}
		}
		if (director)
		{
			int allow = 0;
			if (director.GetAllowDamage())
			{
				allow = 1;
			}
			string uid = director.GetIdentity().GetId();
			string key = uid + "|" + allow.ToString();
			key = key + "|" + takeId + "|" + state + "|" + origin;
			int nowTick = TickMs();
			bool due = false;
			if (key != m_LastDamageKey)
			{
				due = true;
			}
			if ((nowTick - m_LastDamageTickMs) >= 100)
			{
				due = true;
			}
			if (due)
			{
				m_LastDamageKey = key;
				m_LastDamageTickMs = nowTick;
				string line = "[DSBX_QA_TAKE] kind=damage tick_ms=" + nowTick.ToString();
				line = line + " uid=" + uid;
				line = line + " allow_damage=" + allow.ToString();
				line = line + " take_id=" + takeId;
				line = line + " state=" + state;
				Print("" + line);
			}
		}
	}

	void Tick()
	{
		string readJson = DSBX_TakeEngineRegistry.GetServer().ReadJson();
		if (readJson != "")
		{
			string takeId = ExtractText(readJson, "\"take_id\":\"");
			string state = ExtractText(readJson, "\"state\":\"");
			string origin = ExtractText(readJson, "\"origin\":\"");
			m_LastRead = readJson;
			if (state == "ninguna" || takeId == "")
			{
				m_FtoOutside = CurrentFto();
			}
			else if (takeId != m_FtoTakeId)
			{
				m_FtoBefore = m_FtoOutside;
				m_FtoTakeId = takeId;
				m_FtoEmitted = false;
			}
			// kind=take solo al cambiar take_id/state/origin y, si no,
			// como mucho cada 100 ms (t_ms cambia cada tick y no debe
			// inundar el log).
			string takeKey = takeId + "|" + state + "|" + origin;
			int nowTick = TickMs();
			bool takeDue = false;
			if (takeKey != m_LastTakeKey)
			{
				takeDue = true;
			}
			if ((nowTick - m_LastTakeTickMs) >= 100)
			{
				takeDue = true;
			}
			if (takeDue)
			{
				m_LastTakeKey = takeKey;
				m_LastTakeTickMs = nowTick;
				string takeLine = "[DSBX_QA_TAKE] kind=take tick_ms=" + nowTick.ToString();
				takeLine = takeLine + " read=" + readJson;
				Print("" + takeLine);
			}
			EmitDamage(takeId, state, origin);
			if (!m_FtoEmitted && takeId == m_FtoTakeId && (state == "parada" || state == "terminada"))
			{
				m_FtoEmitted = true;
				string ftoLine = "[DSBX_QA_TAKE] kind=fto tick_ms=" + TickMs().ToString();
				ftoLine = ftoLine + " take_id=" + takeId;
				ftoLine = ftoLine + " before=" + m_FtoBefore.ToString();
				ftoLine = ftoLine + " after=" + CurrentFto().ToString();
				Print("" + ftoLine);
			}
		}
	}
}

modded class MissionServer
{
	ref DSBX_QA_F52_ServerProbe m_DsbxF52ServerProbe;

	override void OnMissionStart()
	{
		super.OnMissionStart();
		m_DsbxF52ServerProbe = new DSBX_QA_F52_ServerProbe();
	}

	override void OnUpdate(float timeslice)
	{
		super.OnUpdate(timeslice);
		if (m_DsbxF52ServerProbe)
		{
			m_DsbxF52ServerProbe.Tick();
		}
	}

	override void OnMissionFinish()
	{
		m_DsbxF52ServerProbe = null;
		super.OnMissionFinish();
	}
}
