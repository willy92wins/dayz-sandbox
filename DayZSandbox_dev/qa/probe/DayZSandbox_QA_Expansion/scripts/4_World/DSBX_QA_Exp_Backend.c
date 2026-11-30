// Adaptador de Expansion AI para el spike S3. Símbolos reanclados contra las fuentes de DayZ-Expansion-AI
// 1.9.84 (workshop 2792982069, ai_scripts): eAIGroup.c:123 (CreateGroup), :213 (AddWaypoint), :236
// (GetCurrentWaypoint), :241 (ClearWaypoints), :251 (SetWaypointBehaviour), :633 (SetFaction), :671 (GetFaction),
// eAIBase.c:313 (m_eAI_TargetPositionIsFinal), :347 (m_Expansion_EmoteID), :3926 (SetGroup), :10860
// (Expansion_SetEmote), eAIFactionPassive.c, eAIFactionRaiders.c y AIenums.c:1-13 (eAIWaypointBehavior).
#ifdef EXPANSIONMODAI
modded class eAIBase
{
	// Lee el miembro real donde Expansion_SetEmote guarda el gesto pendiente: sin espejo y sin ponerlo a 0 al
	// ejecutar Expansion_PlayEmote (sin autoCancel Expansion no lo limpia, eAIBase.c:10862-10867,10920-10921).
	int DsbxGetPendingEmoteID()
	{
		return m_Expansion_EmoteID;
	}

	// Último isFinal que el FSM pasó a OverrideTargetPosition (eAIBase.c:5005).
	bool DsbxGetTargetPositionIsFinal()
	{
		return m_eAI_TargetPositionIsFinal;
	}

	// Despierta la FSM si está en Dormant. eAIState_Dormant.OnEntry hace unit.DisableSimulation(true)
	// (eaistate_dormant.c:8) y la transición a PlayEmote solo existe desde
	// Idle/TraversingWaypoints/FollowFormation/Flank (fsm/master.xml:423-433), así que con la FSM dormida
	// Expansion_SetEmote deja m_Expansion_EmoteID sin consumidor. 1.9.84 no expone un wake dedicado: la
	// vía pública que usa el propio LoadFSM es eAIFSM.StartDefault() (eAIBase.c:662-669), que pasa por
	// eAIState_Dormant.OnExit -> unit.DisableSimulation(false) (eaistate_dormant.c:11-17). Solo actúa si
	// el estado actual es Dormant: nunca reinicia una FSM que ya está en Idle/Fighting/PlayEmote.
	void DsbxWakeActor(string why)
	{
		if (!m_FSM || !m_FSM.IsInState("Dormant"))
		{
			return;
		}
		Print("[DSBX_QA_DIAG] wake why=" + why + " actor=" + ToString());
		m_FSM.StartDefault();
	}
}

class DSBX_QA_ExpansionBackend : DSBX_QA_ActorBackend
{
	override bool IsAvailable()
	{
		return true;
	}

	override string ResolveActorClass(string character)
	{
		if (character == "")
		{
			return "";
		}
		// Clase fija "eAI_" + nombre vanilla (eAISurvivor.c): nunca GetQuasiRandom().
		string cls = "eAI_" + character;
		if (!g_Game.ConfigIsExisting("CfgVehicles " + cls))
		{
			return "";
		}
		return cls;
	}

	override PlayerBase CreateActor(string actorClass, vector pos)
	{
		vector p = pos;
		p[1] = g_Game.SurfaceY(pos[0], pos[2]);
		// Sin ECE_DYNAMIC_PERSISTENCY (centraleconomy.c:33): el actor no persiste (#11).
		int flags = ECE_PLACE_ON_SURFACE | ECE_INITAI | ECE_NOLIFETIME | ECE_NOPERSISTENCY_WORLD;
		eAIBase ai = eAIBase.Cast(g_Game.CreateObjectEx(actorClass, p, flags));
		if (!ai)
		{
			return null;
		}
		// Un grupo por actor y facción pasiva (las marcas son del grupo).
		eAIFaction passive = new eAIFactionPassive();
		eAIGroup group = eAIGroup.CreateGroup(passive);
		ai.SetGroup(group);
		// El actor puede nacer ya en Dormant; despertarlo deja la FSM en Idle (master.xml:8) y lista
		// para evaluar la transición a PlayEmote (master.xml:423-433) en cuanto haya gesto pendiente.
		ai.DsbxWakeActor("create");
		return ai;
	}

	override void ReleaseActor(PlayerBase actor)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai)
		{
			return;
		}
		eAIGroup group = ai.GetGroup();
		if (group)
		{
			group.ClearWaypoints();
			group.Delete();
		}
	}

	override bool SetPassive(PlayerBase actor)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai || !ai.GetGroup())
		{
			return false;
		}
		eAIFaction passive = new eAIFactionPassive();
		ai.GetGroup().SetFaction(passive);
		return true;
	}

	override bool SetHostile(PlayerBase actor, string factionKey)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai || !ai.GetGroup())
		{
			return false;
		}
		// Facción de QA: Raiders (no es amiga de infectados ni de otros grupos, eAIFactionRaiders.c).
		if (factionKey != "qa_hostile")
		{
			return false;
		}
		eAIFaction hostile = new eAIFactionRaiders();
		ai.GetGroup().SetFaction(hostile);
		return true;
	}

	override string FactionClass(PlayerBase actor)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai || !ai.GetGroup())
		{
			return "";
		}
		eAIFaction f = ai.GetGroup().GetFaction();
		if (!f)
		{
			return "";
		}
		return f.Type().ToString();
	}

	override bool ClearWaypoints(PlayerBase actor)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai || !ai.GetGroup())
		{
			return false;
		}
		ai.GetGroup().ClearWaypoints();
		return true;
	}

	override bool AddWaypoint(PlayerBase actor, vector pos)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai || !ai.GetGroup())
		{
			return false;
		}
		vector p = pos;
		p[1] = g_Game.SurfaceY(pos[0], pos[2]);
		ai.GetGroup().AddWaypoint(p);
		// Cada nuevo destino re-despierta: el actor vuelve a Dormant ~550 ms después si no hay
		// jugadores/combate y, dormido, el FSM no consume el waypoint del grupo.
		ai.DsbxWakeActor("waypoint");
		return true;
	}

	override bool SetBehaviour(PlayerBase actor, string mode)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai || !ai.GetGroup())
		{
			return false;
		}
		// Nunca ROAMING ni ROAMING_LOCAL (CX-02): el deambular acotado es propio de Sandbox.
		// También se despierta aquí: cambiar el comportamiento de un grupo dormido no lo pone en marcha.
		ai.DsbxWakeActor("behaviour");
		if (mode == "HALT")
		{
			ai.GetGroup().SetWaypointBehaviour(eAIWaypointBehavior.HALT);
			return true;
		}
		if (mode == "ONCE")
		{
			ai.GetGroup().SetWaypointBehaviour(eAIWaypointBehavior.ONCE);
			return true;
		}
		if (mode == "LOOP")
		{
			ai.GetGroup().SetWaypointBehaviour(eAIWaypointBehavior.LOOP);
			return true;
		}
		return false;
	}

	override vector CurrentWaypoint(PlayerBase actor)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai || !ai.GetGroup())
		{
			return vector.Zero;
		}
		// Bomba de despertar del tick de la sonda (DSBX_QA_X_Actor.OnTick pide el waypoint de cada gesto
		// vivo). Sin jugadores el actor vuelve a Dormant ~550 ms despues de cada wake y
		// eAIState_Dormant.OnEntry hace unit.DisableSimulation(true) con el gesto a medias
		// (eaistate_dormant.c:8,27-86; mini_server_diag: nod/shrug/move/come congelados hasta el stop).
		// DsbxWakeActor solo actua si el estado actual es Dormant: no reinicia Idle/Fighting/PlayEmote.
		ai.DsbxWakeActor("tick");
		return ai.GetGroup().GetCurrentWaypoint();
	}

	override bool TargetPositionIsFinal(PlayerBase actor)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai)
		{
			return false;
		}
		return ai.DsbxGetTargetPositionIsFinal();
	}

	override void SetEmote(PlayerBase actor, int emoteId)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai)
		{
			return;
		}
		int dorm = 0;
		if (ai.GetIsSimulationDisabled())
		{
			dorm = 1;
		}
		string beh = "none";
		eAIGroup g = ai.GetGroup();
		if (g)
		{
			beh = typename.EnumToString(eAIWaypointBehavior, g.GetWaypointBehaviour());
		}
		EmoteManager em = actor.GetEmoteManager();
		int canPlay = 0;
		if (em && emoteId != 0 && em.CanPlayEmote(emoteId))
		{
			canPlay = 1;
		}
		Print("[DSBX_QA_DIAG] setemote_before actor=" + actor.ToString() + " emote_id=" + emoteId.ToString() + " is_dormant=" + dorm.ToString() + " wp_beh=" + beh + " can_play=" + canPlay.ToString());
		// Re-despierta en cada petición: el actor vuelve a Dormant ~550 ms después de despertar si no
		// hay jugadores/cCombate, y StartDefault solo rearma el FSM (no cancela el gesto pendiente).
		ai.DsbxWakeActor("setemote");
		// Sin autoCancel: la petición queda pendiente hasta que el FSM pueda ejecutarla o la retiremos con id 0.
		ai.Expansion_SetEmote(emoteId, false, 0);
		dorm = 0;
		if (ai.GetIsSimulationDisabled())
		{
			dorm = 1;
		}
		Print("[DSBX_QA_DIAG] setemote_after actor=" + actor.ToString() + " emote_id=" + emoteId.ToString() + " is_dormant=" + dorm.ToString() + " wp_beh=" + beh + " can_play=" + canPlay.ToString());
	}

	override bool WakeActor(PlayerBase actor)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai)
		{
			return false;
		}
		ai.DsbxWakeActor("roam_tick");
		return true;
	}

	override int PendingEmote(PlayerBase actor)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai)
		{
			return 0;
		}
		return ai.DsbxGetPendingEmoteID();
	}

	override bool EngageThreat(PlayerBase actor, Object inf)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai || !ai.GetGroup() || !inf)
		{
			return false;
		}
		EntityAI ent = EntityAI.Cast(inf);
		if (!ent)
		{
			return false;
		}
		eAITargetInformation info = eAITargetInformation.GetTargetInformation(ent);
		if (!info)
		{
			return false;
		}
		ai.GetGroup().AddTarget(ai, info, 120000, true, 1.0);
		// S3-07 4c7cb29: AddTarget + PrioritizeTargets sin SetIsFightingFSM en 5 s (Eva:1043).
		// El campo es publico (ai_scripts 1.9.84); S3-06 (Eva:1028) si entro al FSM ~0,67 s.
		ai.m_eAI_IsFightingFSM = true;
		return true;
	}

	override bool CombatActive(PlayerBase actor, Object inf)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai || !inf)
		{
			return false;
		}
		// Firmas en ai_scripts.pbo 1.9.84: eAI_GetTargetEntity, GetTarget().GetEntity, m_eAI_IsFightingFSM.
		EntityAI tgt = ai.eAI_GetTargetEntity();
		if (!tgt || tgt != inf)
		{
			return false;
		}
		return ai.m_eAI_IsFightingFSM;
	}

	override bool FightingNow(PlayerBase actor)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai)
		{
			return super.FightingNow(actor);
		}
		if (ai.m_eAI_IsFightingFSM)
		{
			return true;
		}
		eAIGroup g = ai.GetGroup();
		if (g && g.IsInCombat())
		{
			return true;
		}
		return actor.IsFighting();
	}

	override void EndStickyEmote(PlayerBase actor)
	{
		if (!actor)
		{
			return;
		}
		EmoteManager em = actor.GetEmoteManager();
		if (em)
		{
			em.DsbxEndAdditive();
		}
	}

	override void ClearFighting(PlayerBase actor)
	{
		eAIBase ai = eAIBase.Cast(actor);
		if (!ai)
		{
			return;
		}
		ai.m_eAI_IsFightingFSM = false;
		eAIGroup g = ai.GetGroup();
		if (g)
		{
			g.ClearWaypoints();
			eAIFaction passive = new eAIFactionPassive();
			g.SetFaction(passive);
		}
	}
}
#endif
