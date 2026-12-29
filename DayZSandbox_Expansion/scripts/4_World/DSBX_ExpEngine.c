#ifdef EXPANSIONMODAI
// Un actor en Dormant (eaistate_dormant.c: DisableSimulation(true)) no anda ni acaba gestos, y sin jugador cerca
// entra a los ~550 ms. Como el DsbxWakeActor de S3: solo si está en Dormant, por StartDefault (la vía de LoadFSM).
modded class eAIBase
{
	bool m_DsbxActor;

	void DsbxExpWake()
	{
		if (!m_FSM || !m_FSM.IsInState("Dormant"))
		{
			return;
		}
		m_FSM.StartDefault();
	}

	bool DsbxIsAwake()
	{
		if (!m_FSM)
		{
			return false;
		}
		return !m_FSM.IsInState("Dormant");
	}
}

// Despertarlo no basta: sin jugador cerca y con una sola marca, Expansion lo volvia a dormir en cada vuelta y el
// actor avanzaba a pasitos, sin llegar a su marca. Los actores del estudio no se duermen.
modded class eAIState_Dormant
{
	override int Guard()
	{
		if (unit.m_DsbxActor)
		{
			return eAITransition.FAIL;
		}
		return super.Guard();
	}
}

class DSBX_ExpConst
{
	static const float REACH_M = 1.5;
	static const float PARK_M = 0.55;
	static const int PARK_STILL_MS = 200;
	static const float SETTLE_M = 0.05;
	static const int SETTLE_MS = 500;
	// Plazo para la quietud: si el actor no acaba de quedarse quieto, el gesto sale igual (no se queda en cola).
	// Holgado: recorrer el ultimo 1,5 m, frenar y los 500 ms de quietud ya rondan los 2 s, y salir antes lo corta.
	static const int SETTLE_MAX_MS = 5000;
	static const float STUCK_M = 0.25;
	static const int STUCK_MS = 5000;
	static const int ROAM_PAUSE_MS = 1500;
	static const int ROAM_GIVEUP_MS = 60000;
	static const int START_TIMEOUT_MS = 5000;
	static const int PLAY_TIMEOUT_MS = 30000;
}

class DSBX_ExpGesture : Managed
{
	int m_Gi;
	int m_EmoteId;
	int m_AtMark;
	int m_TMs;
	string m_St;
	int m_CbSnap;
	int m_BoundInst;
	float m_RequestedMs;
	float m_PlayingMs;
	float m_WaitMs;
}

class DSBX_ExpEvent : Managed
{
	int m_Gi;
	string m_St;
	int m_TMs;
	string m_Cause;
}

class DSBX_ExpActor : Managed
{
	eAIBase m_Ai;
	string m_Lid;
	string m_Cls;
	vector m_P0;
	float m_Yaw;
	float m_CreatedMs;
	ref array<vector> m_Marks;
	string m_Behaviour;
	float m_Roam;
	int m_MarkI;
	string m_MarkSt;
	ref array<int> m_Reached;
	float m_ArriveDist;
	float m_ArriveYaw;
	bool m_Parked;
	vector m_LastPos;
	float m_LastMoveMs;
	vector m_SettlePos;
	float m_SettleMs;
	int m_Prng;
	vector m_RoamDest;
	float m_RoamSentMs;
	float m_RoamPauseUntil;
	bool m_RoamInPause;
	ref array<ref DSBX_ExpGesture> m_Gestures;
	ref array<ref DSBX_ExpEvent> m_Events;
	bool m_TakePrepared;
	bool m_TakeHoldingOnce;
	bool m_TakeRunning;
	float m_TakeGoMs;
	int m_TakeAwake;
	int m_TakeFto;
	int m_TakeHalt;
	string m_TakeKind;
	vector m_TakePrepPos;
	vector m_TakeGoPos;
	float m_TakePrevTickMs;
	int m_TakeLoMs;
	int m_TakeHiMs;
	bool m_TakeStarted;
	bool m_TakeClockActive;
	float m_TakeStartMs;
}

class DSBX_ExpEmoteHub
{
	protected static DSBX_ExpansionEngine s_Engine;

	static void SetEngine(DSBX_ExpansionEngine engine)
	{
		s_Engine = engine;
	}

	static DSBX_ExpansionEngine GetEngine()
	{
		return s_Engine;
	}
}

class DSBX_ExpansionEngine : DSBX_ActorEngine
{
	protected ref map<string, ref DSBX_ExpActor> m_Actors;
	protected bool m_TakeFtoSaved;
	protected int m_SavedFto;

	void DSBX_ExpansionEngine()
	{
		m_Actors = new map<string, ref DSBX_ExpActor>();
		m_TakeFtoSaved = false;
		m_SavedFto = 0;
		DSBX_ExpEmoteHub.SetEngine(this);
	}

	override string Name()
	{
		return "expansion";
	}

	override bool IsAvailable()
	{
		return true;
	}

	float NowMs()
	{
		return g_Game.GetTickTime() * 1000.0;
	}

	int TickInt()
	{
		return (int)NowMs();
	}

	int SeedLid(string lid)
	{
		int seed = 0;
		int i = 0;
		while (i < lid.Length())
		{
			string ch = lid.Substring(i, 1);
			int c = ch.ToAscii();
			seed = seed + c;
			i = i + 1;
		}
		return seed;
	}

	float NextRnd(DSBX_ExpActor rec)
	{
		rec.m_Prng = (rec.m_Prng * 75 + 74) % 65537;
		return rec.m_Prng / 65537.0;
	}

	float DistXZ(vector a, vector b)
	{
		float dx = a[0] - b[0];
		float dz = a[2] - b[2];
		return Math.Sqrt(dx * dx + dz * dz);
	}

	int EmoteId(string emote)
	{
		if (emote == "EmoteNod") return EmoteConstants.ID_EMOTE_NOD;
		if (emote == "EmoteShake") return EmoteConstants.ID_EMOTE_SHAKE;
		if (emote == "EmoteShrug") return EmoteConstants.ID_EMOTE_SHRUG;
		if (emote == "EmoteClap") return EmoteConstants.ID_EMOTE_CLAP;
		if (emote == "EmoteMove") return EmoteConstants.ID_EMOTE_MOVE;
		if (emote == "EmoteDown") return EmoteConstants.ID_EMOTE_DOWN;
		if (emote == "EmoteCome") return EmoteConstants.ID_EMOTE_COME;
		if (emote == "EmoteTauntThink") return EmoteConstants.ID_EMOTE_TAUNTTHINK;
		return -1;
	}

	void SweepAttachments(eAIBase ai)
	{
		if (!ai || !ai.GetInventory())
		{
			return;
		}
		GameInventory inv = ai.GetInventory();
		array<EntityAI> found = new array<EntityAI>();
		int n = inv.AttachmentCount();
		int i = 0;
		while (i < n)
		{
			EntityAI att = inv.GetAttachmentFromIndex(i);
			if (att)
			{
				found.Insert(att);
			}
			i = i + 1;
		}
		int j = 0;
		while (j < found.Count())
		{
			EntityAI victim = found.Get(j);
			if (!inv.LocalDestroyEntity(victim))
			{
				g_Game.ObjectDelete(victim);
			}
			j = j + 1;
		}
	}

	void HaltGroup(eAIBase ai)
	{
		if (!ai)
		{
			return;
		}
		eAIGroup group = ai.GetGroup();
		if (!group)
		{
			return;
		}
		group.ClearWaypoints();
		group.SetWaypointBehaviour(eAIWaypointBehavior.HALT);
	}

	// La IA de Expansion gira por su cuenta: parada va a m_eAI_DefaultLookAngle (0, norte, si nadie lo pone) y a
	// ratos mira al azar. El actor espera en el angulo que pide la escena; ReleaseFacing lo suelta para andar.
	void FaceYaw(DSBX_ExpActor rec)
	{
		rec.m_Ai.SetOrientation(Vector(rec.m_Yaw, 0, 0));
		rec.m_Ai.m_eAI_DefaultLookAngle = rec.m_Yaw;
		rec.m_Ai.OverrideTurnTarget(true, rec.m_Yaw);
		LookAhead(rec.m_Ai);
	}

	// Con la mirada a mas de 90 grados del camino, Expansion arranca andando de espaldas.
	void LookAhead(eAIBase ai)
	{
		ai.LookAtDirection(vector.Forward);
		ai.AimAtDirection(vector.Forward);
	}

	// Quieto y mirando a donde ya mira.
	void KeepHeading(eAIBase ai)
	{
		vector ori = ai.GetOrientation();
		ai.m_eAI_DefaultLookAngle = ori[0];
		ai.OverrideTurnTarget(true, ori[0]);
		LookAhead(ai);
	}

	// Angulo con el que se queda en su ultima marca: el del tramo, igual en todas las tomas. Si llega rodeando
	// un obstaculo, el que trae al acercarse, para que no se gire al pararse.
	float ArrivalYaw(DSBX_ExpActor rec, vector pos)
	{
		int last = rec.m_Marks.Count() - 1;
		vector mark = rec.m_Marks.Get(last);
		vector from = rec.m_P0;
		if (last > 0)
		{
			from = rec.m_Marks.Get(last - 1);
		}
		vector near = Vector(mark[0] - pos[0], 0, mark[2] - pos[2]);
		vector leg = Vector(mark[0] - from[0], 0, mark[2] - from[2]);
		if (near.Length() < 0.1)
		{
			near = rec.m_Ai.GetDirection();
			near[1] = 0;
		}
		near.Normalize();
		if (leg.Length() < DSBX_ExpConst.REACH_M)
		{
			return near.VectorToAngles()[0];
		}
		leg.Normalize();
		if (vector.Dot(near, leg) < 0.7)
		{
			return near.VectorToAngles()[0];
		}
		return leg.VectorToAngles()[0];
	}

	// Expansion puede pasarse de la ultima marca y volver sobre sus pasos: el gesto de esa marca salia tarde y la
	// toma lo cortaba. Se para al tenerla cerca, en cuanto empieza a alejarse o si ya ha frenado antes de llegar.
	// Sin fijarlo ahi, Expansion lo pone a mirar al azar y cada toma acababa con el cuerpo girado a un lado.
	void ParkAtLastMark(DSBX_ExpActor rec, float dist, vector pos)
	{
		LookAhead(rec.m_Ai);
		if (rec.m_Parked)
		{
			return;
		}
		if (DistXZ(pos, rec.m_LastPos) >= DSBX_ExpConst.SETTLE_M)
		{
			rec.m_LastPos = pos;
			rec.m_LastMoveMs = NowMs();
		}
		bool stopped = NowMs() - rec.m_LastMoveMs >= DSBX_ExpConst.PARK_STILL_MS;
		if (dist < DSBX_ExpConst.PARK_M || dist > rec.m_ArriveDist || stopped)
		{
			rec.m_Parked = true;
			rec.m_Ai.eAI_SetHalt(true);
			rec.m_Ai.m_eAI_DefaultLookAngle = rec.m_ArriveYaw;
			rec.m_Ai.OverrideTurnTarget(true, rec.m_ArriveYaw);
		}
		rec.m_ArriveDist = dist;
	}

	void ReleaseFacing(eAIBase ai)
	{
		ai.eAI_SetHalt(false);
		ai.OverrideTurnTarget(false, 0.0);
		// El giro forzado se queda puesto en la orden de andar: sin quitarlo ahi, camina sin girar hacia su marca.
		if (ai.m_eAI_CommandMove)
		{
			vector ori = ai.GetOrientation();
			ai.m_eAI_CommandMove.SetTurnTarget(ori[0], false);
		}
	}

	void Emit(DSBX_ExpActor rec, int gi, string st, string cause)
	{
		DSBX_ExpEvent ev = new DSBX_ExpEvent();
		ev.m_Gi = gi;
		ev.m_St = st;
		ev.m_TMs = TickInt();
		ev.m_Cause = cause;
		rec.m_Events.Insert(ev);
	}

	void ClearEmote(eAIBase ai)
	{
		if (!ai)
		{
			return;
		}
		ai.Expansion_SetEmote(0, false, 0);
	}

	void FinishGesture(DSBX_ExpActor rec, DSBX_ExpGesture g, string st, string cause)
	{
		Emit(rec, g.m_Gi, st, cause);
		g.m_St = "done";
		g.m_BoundInst = 0;
		ClearEmote(rec.m_Ai);
	}

	void CancelActive(DSBX_ExpActor rec, string cause)
	{
		int i = 0;
		while (i < rec.m_Gestures.Count())
		{
			DSBX_ExpGesture g = rec.m_Gestures.Get(i);
			if (g.m_St == "requested" || g.m_St == "playing")
			{
				FinishGesture(rec, g, "canceled", cause);
			}
			else if (g.m_St == "queued")
			{
				g.m_St = "done";
			}
			i = i + 1;
		}
	}

	bool HasBusyGesture(DSBX_ExpActor rec)
	{
		int i = 0;
		while (i < rec.m_Gestures.Count())
		{
			DSBX_ExpGesture g = rec.m_Gestures.Get(i);
			if (g.m_St == "requested" || g.m_St == "playing")
			{
				return true;
			}
			i = i + 1;
		}
		return false;
	}

	// La marca se da por alcanzada a REACH_M, con el actor aun andando, y DayZ corta el gesto al frenar.
	bool Settled(DSBX_ExpActor rec)
	{
		if (!rec.m_Ai)
		{
			return false;
		}
		vector pos = rec.m_Ai.GetPosition();
		if (DistXZ(pos, rec.m_SettlePos) >= DSBX_ExpConst.SETTLE_M)
		{
			rec.m_SettlePos = pos;
			rec.m_SettleMs = NowMs();
			return false;
		}
		return NowMs() - rec.m_SettleMs >= DSBX_ExpConst.SETTLE_MS;
	}

	bool TriggerReady(DSBX_ExpActor rec, DSBX_ExpGesture g)
	{
		if (g.m_AtMark >= 0)
		{
			if (g.m_AtMark < rec.m_Reached.Count() && rec.m_Reached.Get(g.m_AtMark) == 1)
			{
				// Solo se para en la marca final de ONCE; en las de paso no hay quietud que esperar.
				if (rec.m_Behaviour == "ONCE" && g.m_AtMark == rec.m_Marks.Count() - 1)
				{
					// Con plazo: si el actor no logra quedarse quieto (empujones, temblor del idle), el gesto
					// no puede quedarse en cola para siempre.
					if (g.m_WaitMs < 0.0)
					{
						g.m_WaitMs = NowMs();
					}
					if (NowMs() - g.m_WaitMs >= DSBX_ExpConst.SETTLE_MAX_MS)
					{
						return true;
					}
					return Settled(rec);
				}
				return true;
			}
			return false;
		}
		if (g.m_TMs >= 0)
		{
			if (rec.m_TakeClockActive)
			{
				if (rec.m_TakeStartMs < 0.0)
				{
					return false;
				}
				float takeElapsed = NowMs() - rec.m_TakeStartMs;
				if (takeElapsed >= g.m_TMs)
				{
					return true;
				}
				return false;
			}
			float elapsed = NowMs() - rec.m_CreatedMs;
			if (elapsed >= g.m_TMs)
			{
				return true;
			}
		}
		return false;
	}

	void FireGesture(DSBX_ExpActor rec, DSBX_ExpGesture g)
	{
		if (!rec.m_Ai)
		{
			return;
		}
		g.m_CbSnap = EmoteCB.DsbxCbCounter();
		g.m_BoundInst = 0;
		g.m_RequestedMs = NowMs();
		g.m_St = "requested";
		rec.m_Ai.DsbxExpWake();
		rec.m_Ai.Expansion_SetEmote(g.m_EmoteId, false, 0);
		Emit(rec, g.m_Gi, "requested", "");
	}

	void SendRoamDest(DSBX_ExpActor rec)
	{
		if (!rec.m_Ai || !rec.m_Ai.GetGroup())
		{
			return;
		}
		float ang = Math.PI2 * NextRnd(rec);
		float frac = 0.35 + 0.4 * NextRnd(rec);
		float dist = rec.m_Roam * frac;
		vector dest = Vector(rec.m_P0[0] + Math.Cos(ang) * dist, 0.0, rec.m_P0[2] + Math.Sin(ang) * dist);
		dest[1] = g_Game.SurfaceY(dest[0], dest[2]);
		rec.m_RoamDest = dest;
		rec.m_RoamSentMs = NowMs();
		rec.m_RoamInPause = false;
		rec.m_MarkI = -1;
		rec.m_MarkSt = "moving";
		eAIGroup group = rec.m_Ai.GetGroup();
		ReleaseFacing(rec.m_Ai);
		group.ClearWaypoints();
		// Como S3 (SendRoamDest de DSBX_QA_X_Actor.c): ONCE con dos marcas, la posición actual y el destino.
		group.AddWaypoint(rec.m_Ai.GetPosition());
		group.AddWaypoint(dest);
		group.SetWaypointBehaviour(eAIWaypointBehavior.ONCE);
	}

	void MarkReached(DSBX_ExpActor rec, int idx)
	{
		while (rec.m_Reached.Count() <= idx)
		{
			rec.m_Reached.Insert(0);
		}
		rec.m_Reached.Set(idx, 1);
	}

	override string Spawn(string lid, string cls, vector pos, float yaw, array<string> items)
	{
		if (m_Actors.Get(lid))
		{
			Despawn(lid);
		}
		string engineCls = "eAI_" + cls;
		string cfgPath = "CfgVehicles " + engineCls;
		if (!g_Game.ConfigIsExisting(cfgPath))
		{
			return "unknown_class";
		}
		vector p = pos;
		p[1] = g_Game.SurfaceY(pos[0], pos[2]);
		int flags = ECE_PLACE_ON_SURFACE | ECE_INITAI | ECE_NOLIFETIME | ECE_NOPERSISTENCY_WORLD;
		eAIBase ai = eAIBase.Cast(g_Game.CreateObjectEx(engineCls, p, flags));
		if (!ai)
		{
			return "spawn_failed";
		}
		ai.m_DsbxActor = true;
		ai.SetOrientation(Vector(yaw, 0, 0));
		eAIFaction passive = new eAIFactionPassive();
		eAIGroup group = eAIGroup.CreateGroup(passive);
		ai.SetGroup(group);
		ai.DsbxExpWake();
		SweepAttachments(ai);
		DSBX_ExpActor rec = new DSBX_ExpActor();
		rec.m_Ai = ai;
		rec.m_Lid = lid;
		rec.m_Cls = cls;
		rec.m_P0 = ai.GetPosition();
		rec.m_Yaw = yaw;
		rec.m_CreatedMs = NowMs();
		rec.m_Marks = new array<vector>();
		rec.m_Behaviour = "HOLD";
		rec.m_Roam = 0;
		rec.m_MarkI = -1;
		rec.m_MarkSt = "idle";
		rec.m_Reached = new array<int>();
		rec.m_LastPos = rec.m_P0;
		rec.m_LastMoveMs = rec.m_CreatedMs;
		rec.m_Prng = SeedLid(lid);
		rec.m_Gestures = new array<ref DSBX_ExpGesture>();
		rec.m_Events = new array<ref DSBX_ExpEvent>();
		m_Actors.Set(lid, rec);
		FaceYaw(rec);
		Print("[DSBX] exp_spawn lid=" + lid + " ent=" + ai.ToString() + " t=" + TickInt().ToString());
		if (items)
		{
			int i = 0;
			while (i < items.Count())
			{
				string itemClass = items.Get(i);
				EntityAI dressed = ai.GetInventory().CreateAttachment(itemClass);
				if (!dressed)
				{
					Despawn(lid);
					return "wardrobe_failed";
				}
				i = i + 1;
			}
		}
		return "";
	}

	override string SetMarks(string lid, array<vector> marks, string behaviour, float roam)
	{
		DSBX_ExpActor rec = m_Actors.Get(lid);
		if (!rec)
		{
			return "unknown_actor";
		}
		if (behaviour != "HOLD" && behaviour != "ONCE" && behaviour != "LOOP" && behaviour != "ROAM")
		{
			return "bad_behaviour";
		}
		if ((behaviour == "ONCE" || behaviour == "LOOP") && (!marks || marks.Count() == 0))
		{
			return "bad_marks";
		}
		rec.m_Marks = new array<vector>();
		rec.m_Reached = new array<int>();
		if (marks)
		{
			int i = 0;
			while (i < marks.Count())
			{
				vector m = marks.Get(i);
				m[1] = g_Game.SurfaceY(m[0], m[2]);
				rec.m_Marks.Insert(m);
				rec.m_Reached.Insert(0);
				i = i + 1;
			}
		}
		rec.m_Behaviour = behaviour;
		rec.m_Roam = roam;
		if (!rec.m_Ai || !rec.m_Ai.GetGroup())
		{
			return "";
		}
		eAIGroup group = rec.m_Ai.GetGroup();
		group.ClearWaypoints();
		// Nadie anda al aplicar: cada uno espera en su sitio y sale con la toma (TakeGo). Si echase a andar ya, la
		// primera toma empezaria con el actor en su marca y repetir no volveria a la misma escena.
		group.SetWaypointBehaviour(eAIWaypointBehavior.HALT);
		rec.m_Prng = SeedLid(lid);
		rec.m_MarkI = -1;
		rec.m_MarkSt = "idle";
		return "";
	}

	override string RequestGesture(string lid, int gi, string emote, int atMark, int tMs)
	{
		DSBX_ExpActor rec = m_Actors.Get(lid);
		if (!rec)
		{
			return "unknown_actor";
		}
		int emoteId = EmoteId(emote);
		if (emoteId < 0)
		{
			return "unknown_emote";
		}
		DSBX_ExpGesture g = new DSBX_ExpGesture();
		g.m_Gi = gi;
		g.m_EmoteId = emoteId;
		g.m_AtMark = atMark;
		g.m_TMs = tMs;
		g.m_St = "queued";
		g.m_CbSnap = 0;
		g.m_BoundInst = 0;
		g.m_WaitMs = -1.0;
		rec.m_Gestures.Insert(g);
		return "";
	}

	override string Gestures(string lid)
	{
		DSBX_ExpActor rec = m_Actors.Get(lid);
		if (!rec)
		{
			return "";
		}
		string acc = "";
		int i = 0;
		while (i < rec.m_Events.Count())
		{
			DSBX_ExpEvent ev = rec.m_Events.Get(i);
			string lidJson = DSBX_Wire.WireText(rec.m_Lid);
			string stJson = DSBX_Wire.WireText(ev.m_St);
			string giJson = ev.m_Gi.ToString();
			string tJson = ev.m_TMs.ToString();
			string causeJson = "null";
			if (ev.m_Cause != "")
			{
				causeJson = DSBX_Wire.WireText(ev.m_Cause);
			}
			string piece = "[" + lidJson + "," + giJson + "," + stJson + "," + tJson + "," + causeJson + "]";
			if (acc != "")
			{
				acc = acc + ",";
			}
			acc = acc + piece;
			i = i + 1;
		}
		return acc;
	}

	override string State(string lid)
	{
		DSBX_ExpActor rec = m_Actors.Get(lid);
		if (!rec)
		{
			return "unknown_actor";
		}
		int tMs = TickInt();
		string tJson = tMs.ToString();
		string lidJson = DSBX_Wire.WireText(lid);
		if (!rec.m_Ai || !rec.m_Ai.IsAlive())
		{
			return "[" + lidJson + ",null,null,null,null,null,[],-1,\"idle\"," + tJson + "]";
		}
		vector pos = rec.m_Ai.GetPosition();
		vector ori = rec.m_Ai.GetOrientation();
		int xMm = 0;
		int yMm = 0;
		int zMm = 0;
		int yawMdeg = 0;
		bool okX = DSBX_SceneWire.MetersToMmChecked(pos[0], 0, DSBX_SceneConst.MAX_XZ_MM, xMm);
		bool okY = DSBX_SceneWire.MetersToMmChecked(pos[1], -DSBX_SceneConst.MAX_Y_MM, DSBX_SceneConst.MAX_Y_MM, yMm);
		bool okZ = DSBX_SceneWire.MetersToMmChecked(pos[2], 0, DSBX_SceneConst.MAX_XZ_MM, zMm);
		bool okYaw = DSBX_SceneWire.YawDegToMdegChecked(ori[0], yawMdeg);
		if (!okX || !okY || !okZ || !okYaw)
		{
			return "bad_position";
		}
		string itemsJson = "";
		if (rec.m_Ai.GetInventory())
		{
			GameInventory inv = rec.m_Ai.GetInventory();
			int n = inv.AttachmentCount();
			int i = 0;
			while (i < n)
			{
				EntityAI att = inv.GetAttachmentFromIndex(i);
				if (att)
				{
					string typ = att.GetType();
					string itemJson = DSBX_Wire.WireText(typ);
					if (itemsJson != "")
					{
						itemsJson = itemsJson + ",";
					}
					itemsJson = itemsJson + itemJson;
				}
				i = i + 1;
			}
		}
		string clsJson = DSBX_Wire.WireText(rec.m_Cls);
		string xJson = xMm.ToString();
		string yJson = yMm.ToString();
		string zJson = zMm.ToString();
		string yawJson = yawMdeg.ToString();
		string miJson = rec.m_MarkI.ToString();
		string stJson = DSBX_Wire.WireText(rec.m_MarkSt);
		// En cuatro pasos: una sola concatenación de 21 términos da ES-FORMULA-TOO-COMPLEX en el linter.
		string row = "[" + lidJson + "," + clsJson + ",";
		row = row + xJson + "," + yJson + "," + zJson + ",";
		row = row + yawJson + ",[" + itemsJson + "],";
		row = row + miJson + "," + stJson + "," + tJson + "]";
		return row;
	}

	void RestoreTakeFto()
	{
		if (m_TakeFtoSaved)
		{
			eAIBase.s_eAI_FTO = m_SavedFto;
			m_TakeFtoSaved = false;
		}
	}

	override string Stop(string lid)
	{
		RestoreTakeFto();
		DSBX_ExpActor rec = m_Actors.Get(lid);
		if (!rec)
		{
			return "unknown_actor";
		}
		if (!rec.m_TakePrepared)
		{
			return "";
		}
		if (rec.m_Ai)
		{
			rec.m_Ai.eAI_SetHalt(false);
		}
		HaltGroup(rec.m_Ai);
		if (rec.m_Ai)
		{
			KeepHeading(rec.m_Ai);
		}
		rec.m_MarkI = -1;
		rec.m_MarkSt = "idle";
		rec.m_Behaviour = "HOLD";
		CancelActive(rec, "stop");
		rec.m_TakeRunning = false;
		rec.m_TakeHoldingOnce = false;
		rec.m_TakeClockActive = false;
		return "";
	}

	override string Despawn(string lid)
	{
		DSBX_ExpActor rec = m_Actors.Get(lid);
		if (!rec)
		{
			return "";
		}
		HaltGroup(rec.m_Ai);
		rec.m_MarkI = -1;
		rec.m_MarkSt = "idle";
		CancelActive(rec, "stop");
		if (rec.m_Ai)
		{
			eAIGroup group = rec.m_Ai.GetGroup();
			if (group)
			{
				group.ClearWaypoints();
				group.Delete();
			}
			g_Game.ObjectDelete(rec.m_Ai);
			rec.m_Ai = null;
		}
		m_Actors.Remove(lid);
		return "";
	}

	override string TakePrepare(string actorId)
	{
		DSBX_ExpActor rec = m_Actors.Get(actorId);
		if (!rec || !rec.m_Ai || !rec.m_Ai.IsAlive())
		{
			return "unknown_actor";
		}
		rec.m_TakePrepared = true;
		rec.m_TakeHoldingOnce = false;
		rec.m_TakeRunning = false;
		rec.m_TakeGoMs = 0.0;
		rec.m_TakeAwake = 0;
		rec.m_TakeFto = 0;
		rec.m_TakeHalt = 0;
		rec.m_TakeKind = "";
		rec.m_TakeLoMs = -1;
		rec.m_TakeHiMs = -1;
		rec.m_TakeStarted = false;
		rec.m_TakeClockActive = true;
		rec.m_TakeStartMs = -1.0;

		rec.m_Ai.DsbxExpWake();
		if (rec.m_Ai.DsbxIsAwake())
		{
			rec.m_TakeAwake = 1;
		}

		if (!m_TakeFtoSaved)
		{
			m_SavedFto = eAIBase.s_eAI_FTO;
			m_TakeFtoSaved = true;
		}
		eAIBase.s_eAI_FTO = 0;
		rec.m_TakeFto = eAIBase.s_eAI_FTO;
		rec.m_TakePrepPos = rec.m_Ai.GetPosition();

		eAIGroup group = rec.m_Ai.GetGroup();
		if ((rec.m_Behaviour == "ONCE" || rec.m_Behaviour == "LOOP") && rec.m_Marks && rec.m_Marks.Count() > 0 && group)
		{
			group.ClearWaypoints();
			int wi = 0;
			while (wi < rec.m_Marks.Count())
			{
				group.AddWaypoint(rec.m_Marks.Get(wi));
				wi = wi + 1;
			}
			if (rec.m_Behaviour == "ONCE")
			{
				group.SetWaypointBehaviour(eAIWaypointBehavior.ONCE);
			}
			else
			{
				group.SetWaypointBehaviour(eAIWaypointBehavior.LOOP);
			}
			rec.m_Ai.eAI_SetHalt(true);
			ExpansionPathHandler pf = rec.m_Ai.GetPathFinding();
			if (pf)
			{
				pf.SetTarget(rec.m_Marks.Get(0));
				pf.ForceRecalculate(true);
			}
			rec.m_TakeHoldingOnce = true;
			rec.m_TakeHalt = 0;
			rec.m_MarkI = 0;
			rec.m_MarkSt = "idle";
		}
		else if (rec.m_Behaviour == "HOLD")
		{
			rec.m_Ai.eAI_SetHalt(false);
			HaltGroup(rec.m_Ai);
			rec.m_TakeHoldingOnce = false;
			rec.m_TakeHalt = 1;
		}
		else if (rec.m_Behaviour == "ROAM")
		{
			rec.m_Ai.eAI_SetHalt(false);
			HaltGroup(rec.m_Ai);
			rec.m_TakeHoldingOnce = false;
			rec.m_TakeHalt = 0;
			rec.m_MarkI = -1;
			rec.m_MarkSt = "idle";
		}
		else
		{
			rec.m_Ai.eAI_SetHalt(false);
			rec.m_TakeHoldingOnce = false;
			rec.m_TakeHalt = 0;
		}
		FaceYaw(rec);

		CancelActive(rec, "stop");
		int gi = 0;
		while (gi < rec.m_Gestures.Count())
		{
			DSBX_ExpGesture g = rec.m_Gestures.Get(gi);
			if (g)
			{
				g.m_St = "queued";
				g.m_BoundInst = 0;
				g.m_WaitMs = -1.0;
			}
			gi = gi + 1;
		}
		// El actor pudo llegar a su marca entre aplicar y preparar: la toma empieza sin marcas alcanzadas.
		int ri = 0;
		while (ri < rec.m_Reached.Count())
		{
			rec.m_Reached.Set(ri, 0);
			ri = ri + 1;
		}
		rec.m_SettlePos = vector.Zero;
		return "";
	}

	override string TakeGo(string actorId, float goMs)
	{
		DSBX_ExpActor rec = m_Actors.Get(actorId);
		if (!rec || !rec.m_Ai || !rec.m_Ai.IsAlive())
		{
			return "unknown_actor";
		}
		rec.m_TakeGoMs = goMs;
		rec.m_TakeStartMs = goMs;
		rec.m_TakeClockActive = true;
		rec.m_TakeRunning = true;
		rec.m_TakeStarted = false;
		rec.m_TakeLoMs = -1;
		rec.m_TakeHiMs = -1;
		rec.m_TakePrevTickMs = goMs;
		rec.m_TakeGoPos = rec.m_Ai.GetPosition();
		rec.m_TakeKind = "";
		bool stayedStill = rec.m_TakePrepared && DistXZ(rec.m_TakeGoPos, rec.m_TakePrepPos) < 0.05;
		rec.m_Ai.eAI_SetHalt(false);

		if (rec.m_Behaviour == "HOLD")
		{
			if (stayedStill)
			{
				rec.m_TakeHalt = 1;
			}
			else
			{
				rec.m_TakeHalt = 0;
			}
		}
		else if (rec.m_Behaviour == "ONCE" && rec.m_Marks && rec.m_Marks.Count() > 0)
		{
			eAIGroup groupOnce = rec.m_Ai.GetGroup();
			if (groupOnce)
			{
				ReleaseFacing(rec.m_Ai);
				if (rec.m_TakeHoldingOnce)
				{
					if (stayedStill)
					{
						rec.m_TakeHalt = 1;
					}
					else
					{
						rec.m_TakeHalt = 0;
					}
				}
				else
				{
					groupOnce.ClearWaypoints();
					int wi = 0;
					while (wi < rec.m_Marks.Count())
					{
						groupOnce.AddWaypoint(rec.m_Marks.Get(wi));
						wi = wi + 1;
					}
					groupOnce.SetWaypointBehaviour(eAIWaypointBehavior.ONCE);
					rec.m_TakeHalt = 0;
				}
				rec.m_TakeHoldingOnce = false;
				rec.m_MarkI = 0;
				rec.m_MarkSt = "moving";
				rec.m_LastPos = rec.m_TakeGoPos;
				rec.m_LastMoveMs = goMs;
				rec.m_TakeKind = "move";
			}
			else
			{
				rec.m_TakeHoldingOnce = false;
				rec.m_TakeHalt = 0;
			}
		}
		else if (rec.m_Behaviour == "LOOP" && rec.m_Marks && rec.m_Marks.Count() > 0)
		{
			eAIGroup groupLoop = rec.m_Ai.GetGroup();
			if (groupLoop)
			{
				ReleaseFacing(rec.m_Ai);
				if (!rec.m_TakeHoldingOnce)
				{
					groupLoop.ClearWaypoints();
					int wl = 0;
					while (wl < rec.m_Marks.Count())
					{
						groupLoop.AddWaypoint(rec.m_Marks.Get(wl));
						wl = wl + 1;
					}
					groupLoop.SetWaypointBehaviour(eAIWaypointBehavior.LOOP);
				}
				rec.m_TakeHoldingOnce = false;
				rec.m_TakeHalt = 0;
				rec.m_MarkI = 0;
				rec.m_MarkSt = "moving";
				rec.m_LastPos = rec.m_TakeGoPos;
				rec.m_LastMoveMs = goMs;
				rec.m_TakeKind = "move";
			}
			else
			{
				rec.m_TakeHoldingOnce = false;
				rec.m_TakeHalt = 0;
			}
		}
		else if (rec.m_Behaviour == "ROAM")
		{
			rec.m_TakeHoldingOnce = false;
			rec.m_TakeHalt = 0;
			SendRoamDest(rec);
			rec.m_TakeKind = "move";
		}
		else
		{
			rec.m_TakeHoldingOnce = false;
			rec.m_TakeHalt = 0;
		}

		int gi = 0;
		while (gi < rec.m_Gestures.Count())
		{
			DSBX_ExpGesture g = rec.m_Gestures.Get(gi);
			if (g && g.m_St == "queued" && g.m_AtMark < 0 && g.m_TMs == 0)
			{
				FireGesture(rec, g);
				if (rec.m_TakeKind == "")
				{
					rec.m_TakeKind = "gesture";
				}
				break;
			}
			gi = gi + 1;
		}
		return "";
	}

	override string TakeMarks(string actorId)
	{
		DSBX_ExpActor rec = m_Actors.Get(actorId);
		if (!rec || !rec.m_TakePrepared)
		{
			return "";
		}
		int loOut = -1;
		int hiOut = -1;
		if (rec.m_TakeStarted && rec.m_TakeLoMs >= 0 && rec.m_TakeHiMs >= rec.m_TakeLoMs && rec.m_TakeHiMs <= 60000)
		{
			loOut = rec.m_TakeLoMs;
			hiOut = rec.m_TakeHiMs;
		}
		string aidJson = DSBX_Wire.WireText(rec.m_Lid);
		string kindJson = DSBX_Wire.WireText(rec.m_TakeKind);
		string outJson = "{\"actor_id\":" + aidJson + ",\"kind\":" + kindJson;
		outJson = outJson + ",\"lo_ms\":" + loOut.ToString() + ",\"hi_ms\":" + hiOut.ToString();
		outJson = outJson + ",\"awake\":" + rec.m_TakeAwake.ToString() + ",\"fto\":" + rec.m_TakeFto.ToString();
		outJson = outJson + ",\"halt\":" + rec.m_TakeHalt.ToString() + "}";
		return outJson;
	}

	void TickTakeMarks(DSBX_ExpActor rec, vector pos)
	{
		if (!rec.m_TakeRunning || rec.m_TakeStarted)
		{
			return;
		}
		float now = NowMs();
		float rel = now - rec.m_TakeGoMs;
		if (rel > 3000.0)
		{
			rec.m_TakeRunning = false;
			return;
		}
		if (rec.m_TakeKind == "move")
		{
			if (DistXZ(pos, rec.m_TakeGoPos) >= 0.05)
			{
				int loM = (int)Math.Round(rec.m_TakePrevTickMs - rec.m_TakeGoMs);
				int hiM = (int)Math.Round(rel);
				if (loM < 0)
				{
					loM = 0;
				}
				if (hiM < loM)
				{
					hiM = loM;
				}
				rec.m_TakeLoMs = loM;
				rec.m_TakeHiMs = hiM;
				rec.m_TakeStarted = true;
				rec.m_TakeRunning = false;
				return;
			}
		}
		rec.m_TakePrevTickMs = now;
	}

	void TickMarks(DSBX_ExpActor rec, vector pos)
	{
		if (rec.m_TakeHoldingOnce)
		{
			return;
		}
		if (rec.m_Behaviour != "ONCE" && rec.m_Behaviour != "LOOP")
		{
			return;
		}
		if (rec.m_MarkI < 0 || rec.m_MarkI >= rec.m_Marks.Count())
		{
			return;
		}
		vector mark = rec.m_Marks.Get(rec.m_MarkI);
		if (rec.m_MarkSt == "arrived")
		{
			ParkAtLastMark(rec, DistXZ(pos, mark), pos);
			return;
		}
		if (DistXZ(pos, mark) < DSBX_ExpConst.REACH_M)
		{
			MarkReached(rec, rec.m_MarkI);
			if (rec.m_Behaviour == "ONCE")
			{
				if (rec.m_MarkI >= rec.m_Marks.Count() - 1)
				{
					rec.m_MarkSt = "arrived";
					rec.m_Parked = false;
					rec.m_ArriveDist = DistXZ(pos, mark);
					rec.m_ArriveYaw = ArrivalYaw(rec, pos);
				}
				else
				{
					rec.m_MarkI = rec.m_MarkI + 1;
					rec.m_MarkSt = "moving";
				}
			}
			else
			{
				rec.m_MarkI = (rec.m_MarkI + 1) % rec.m_Marks.Count();
				rec.m_MarkSt = "moving";
			}
			rec.m_LastPos = pos;
			rec.m_LastMoveMs = NowMs();
			return;
		}
		if (DistXZ(pos, rec.m_LastPos) >= DSBX_ExpConst.STUCK_M)
		{
			rec.m_LastPos = pos;
			rec.m_LastMoveMs = NowMs();
			if (rec.m_MarkSt == "unreachable")
			{
				rec.m_MarkSt = "moving";
			}
		}
		else
		{
			if (NowMs() - rec.m_LastMoveMs >= DSBX_ExpConst.STUCK_MS)
			{
				rec.m_MarkSt = "unreachable";
			}
		}
	}

	void TickRoam(DSBX_ExpActor rec, vector pos)
	{
		if (rec.m_TakeClockActive && rec.m_TakeStartMs < 0.0)
		{
			return;
		}
		if (rec.m_Behaviour != "ROAM")
		{
			return;
		}
		rec.m_MarkI = -1;
		if (rec.m_RoamInPause)
		{
			rec.m_MarkSt = "idle";
			if (NowMs() >= rec.m_RoamPauseUntil)
			{
				SendRoamDest(rec);
			}
			return;
		}
		if (DistXZ(pos, rec.m_RoamDest) < DSBX_ExpConst.REACH_M)
		{
			rec.m_MarkSt = "idle";
			rec.m_RoamInPause = true;
			rec.m_RoamPauseUntil = NowMs() + DSBX_ExpConst.ROAM_PAUSE_MS;
			return;
		}
		if (NowMs() - rec.m_RoamSentMs >= DSBX_ExpConst.ROAM_GIVEUP_MS)
		{
			SendRoamDest(rec);
		}
	}

	void TickGestures(DSBX_ExpActor rec)
	{
		float now = NowMs();
		int i = 0;
		while (i < rec.m_Gestures.Count())
		{
			DSBX_ExpGesture g = rec.m_Gestures.Get(i);
			if (g.m_St == "requested")
			{
				if (now - g.m_RequestedMs >= DSBX_ExpConst.START_TIMEOUT_MS)
				{
					FinishGesture(rec, g, "expired", "timeout");
				}
			}
			else if (g.m_St == "playing")
			{
				if (now - g.m_PlayingMs >= DSBX_ExpConst.PLAY_TIMEOUT_MS)
				{
					FinishGesture(rec, g, "expired", "timeout");
				}
			}
			i = i + 1;
		}
		if (HasBusyGesture(rec))
		{
			return;
		}
		int best = -1;
		int bestGi = 0;
		int j = 0;
		while (j < rec.m_Gestures.Count())
		{
			DSBX_ExpGesture cand = rec.m_Gestures.Get(j);
			if (cand.m_St == "queued" && TriggerReady(rec, cand))
			{
				if (best < 0 || cand.m_Gi < bestGi)
				{
					best = j;
					bestGi = cand.m_Gi;
				}
			}
			j = j + 1;
		}
		if (best >= 0)
		{
			FireGesture(rec, rec.m_Gestures.Get(best));
		}
	}

	void Tick(float timeslice)
	{
		foreach (string lid, DSBX_ExpActor rec : m_Actors)
		{
			if (!rec || !rec.m_Ai || !rec.m_Ai.IsAlive())
			{
				continue;
			}
			rec.m_Ai.DsbxExpWake();
			if (rec.m_TakeHoldingOnce)
			{
				LookAhead(rec.m_Ai);
			}
			vector pos = rec.m_Ai.GetPosition();
			TickMarks(rec, pos);
			TickRoam(rec, pos);
			TickGestures(rec);
			TickTakeMarks(rec, pos);
		}
	}

	DSBX_ExpActor FindByPlayer(PlayerBase player)
	{
		if (!player)
		{
			return null;
		}
		foreach (string lid, DSBX_ExpActor rec : m_Actors)
		{
			if (rec && rec.m_Ai == player)
			{
				return rec;
			}
		}
		return null;
	}

	DSBX_ExpGesture FindBound(DSBX_ExpActor rec, int cbInstId)
	{
		int i = 0;
		while (i < rec.m_Gestures.Count())
		{
			DSBX_ExpGesture g = rec.m_Gestures.Get(i);
			if (g.m_BoundInst == cbInstId && (g.m_St == "requested" || g.m_St == "playing"))
			{
				return g;
			}
			i = i + 1;
		}
		return null;
	}

	void OnBound(PlayerBase player, int cbInstId, int gestureId, int cmdId)
	{
		DSBX_ExpActor rec = FindByPlayer(player);
		string lidLog = "-";
		if (rec)
		{
			lidLog = rec.m_Lid;
		}
		Print("[DSBX] exp_emotecb lid=" + lidLog + " ent=" + player.ToString() + " gesture=" + gestureId.ToString() + " inst=" + cbInstId.ToString() + " t=" + TickInt().ToString());
		if (!rec)
		{
			return;
		}
		int i = 0;
		while (i < rec.m_Gestures.Count())
		{
			DSBX_ExpGesture g = rec.m_Gestures.Get(i);
			if (g.m_St == "requested" && g.m_EmoteId == gestureId && cbInstId > g.m_CbSnap)
			{
				g.m_BoundInst = cbInstId;
				return;
			}
			i = i + 1;
		}
	}

	void OnState(PlayerBase player, int cbInstId, int oldState, int newState)
	{
		DSBX_ExpActor rec = FindByPlayer(player);
		if (!rec)
		{
			return;
		}
		DSBX_ExpGesture g = FindBound(rec, cbInstId);
		if (!g)
		{
			return;
		}
		if (g.m_St == "requested" && oldState == 0 && newState != 0)
		{
			g.m_St = "playing";
			g.m_PlayingMs = NowMs();
			Emit(rec, g.m_Gi, "playing", "");
			if (rec.m_TakeRunning && !rec.m_TakeStarted && rec.m_TakeKind == "gesture")
			{
				float relG = g.m_PlayingMs - rec.m_TakeGoMs;
				if (relG <= 3000.0)
				{
					int loG = (int)Math.Round(rec.m_TakePrevTickMs - rec.m_TakeGoMs);
					int hiG = (int)Math.Round(relG);
					if (loG < 0)
					{
						loG = 0;
					}
					if (hiG < loG)
					{
						hiG = loG;
					}
					rec.m_TakeLoMs = loG;
					rec.m_TakeHiMs = hiG;
					rec.m_TakeStarted = true;
					rec.m_TakeRunning = false;
				}
			}
		}
	}

	void OnFinish(PlayerBase player, int cbInstId, bool pCanceled)
	{
		DSBX_ExpActor rec = FindByPlayer(player);
		if (!rec)
		{
			return;
		}
		DSBX_ExpGesture g = FindBound(rec, cbInstId);
		if (!g)
		{
			return;
		}
		if (pCanceled)
		{
			FinishGesture(rec, g, "canceled", "interrupted");
		}
		else
		{
			FinishGesture(rec, g, "finished", "");
		}
	}
}

modded class EmoteCB
{
	protected static int s_DsbxNextCbInstId;
	protected int m_DsbxCbInstId;

	static int DsbxCbCounter()
	{
		return s_DsbxNextCbInstId;
	}

	void DsbxOnBound(PlayerBase player, EmoteManager mgr, int gestureId, int cmdId)
	{
		if (m_DsbxCbInstId == 0)
		{
			s_DsbxNextCbInstId = s_DsbxNextCbInstId + 1;
			m_DsbxCbInstId = s_DsbxNextCbInstId;
		}
		EnableStateChangeCallback();
		DSBX_ExpansionEngine engine = DSBX_ExpEmoteHub.GetEngine();
		if (engine)
		{
			engine.OnBound(player, m_DsbxCbInstId, gestureId, cmdId);
		}
	}

	override void OnStateChange(int pOldState, int pCurrentState)
	{
		super.OnStateChange(pOldState, pCurrentState);
		DSBX_ExpansionEngine engine = DSBX_ExpEmoteHub.GetEngine();
		if (engine)
		{
			engine.OnState(m_player, m_DsbxCbInstId, pOldState, pCurrentState);
		}
	}

	override void OnFinish(bool pCanceled)
	{
		super.OnFinish(pCanceled);
		DSBX_ExpansionEngine engine = DSBX_ExpEmoteHub.GetEngine();
		if (engine)
		{
			engine.OnFinish(m_player, m_DsbxCbInstId, pCanceled);
		}
	}
}

modded class EmoteManager
{
	override protected void CreateEmoteCallback(typename callbacktype, int id, int mask, bool fullbody)
	{
		super.CreateEmoteCallback(callbacktype, id, mask, fullbody);
		if (m_Callback)
		{
			m_Callback.DsbxOnBound(m_Player, this, m_CurrentGestureID, id);
		}
	}
}
#endif
