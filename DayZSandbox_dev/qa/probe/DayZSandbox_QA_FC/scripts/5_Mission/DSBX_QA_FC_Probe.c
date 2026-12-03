// Sonda QA de cliente para la partida de camara libre FC1-FC5.
// Emite por frame lo mismo que la sonda F4 ([DSBX_F4] en
// qa/probe/DayZSandbox_QA_F4/scripts/5_Mission/DSBX_QA_F4_Probe.c) con
// prefijo unico [DSBX_FC], mas free_pow y el aviso de marca leidos con una
// clase modificada de DSBX_CamClient (abajo), la posicion del jugador y
// el foco de la ventana. Ejecuta las pulsaciones que el runner deja en
// $profile:dsbx_qa_fc.txt ("<seq> <verbo> <accion> <cuenta>", verbos
// press/pulses/hold/release/releaseall) con
// PlayerBase.GetInputInterface().SyncedOverride(nombre, 1.0,
// OverrideInputType.PRESS|HOLD, false) dentro de INPUT_OVERRIDE
// (scripts/3_game/inputapi/uainput.c:180-195, medido el 2026-12-03:
// SendInput no dispara acciones UAInput y SyncedOverride si llega a lo
// que lee DSBX_CamClient.TickFree). Una pulsacion se arma al final de
// MissionGameplay.OnUpdate (despues de super), el producto la lee una
// vez en el frame siguiente y la sonda la quita ahi; entre dos
// pulsaciones seguidas queda al menos un frame sin la accion.
// Control REAL: MissionGameplay.IsControlDisabled(),
// GetControlDisabledMode() e IsInputExcludeActive("menu") (como F4).
// Visibilidad REAL: IngameHudVisibility.IsElementVisible() con respaldo
// por mascara (como F4). Foco REAL: Input.HasGameFocus()
// (scripts/3_game/tools/input.c:34).

modded class DSBX_CamClient
{
	int DSBX_QA_FC_FreePow()
	{
		return m_FreePow;
	}

	bool DSBX_QA_FC_MarkHintVisible()
	{
		bool visible = false;
		if (m_MarkHint)
		{
			visible = m_MarkHint.IsVisible();
		}
		return visible;
	}
}

class DSBX_QA_FC_Probe : Managed
{
	int m_Frame;
	bool m_HelloDone;
	bool m_WasActive;
	int m_LastHudFrame;
	int m_LastHudTickMs;
	int m_KeySeq;
	int m_LastKeyPollMs;
	string m_PulseAction;
	int m_PulseTotal;
	int m_PulseDone;
	int m_PulsePhase;
	int m_PulseSeq;
	ref TStringArray m_Holds;

	void DSBX_QA_FC_Probe()
	{
		m_Frame = 0;
		m_HelloDone = false;
		m_WasActive = false;
		m_LastHudFrame = 0;
		m_LastHudTickMs = -1000;
		m_KeySeq = 0;
		m_LastKeyPollMs = -1000;
		m_PulseAction = "";
		m_PulseTotal = 0;
		m_PulseDone = 0;
		m_PulsePhase = 0;
		m_PulseSeq = 0;
		m_Holds = new TStringArray();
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

	int FocusNow()
	{
		int focus = 0;
		if (g_Game)
		{
			Input inp = g_Game.GetInput();
			if (inp)
			{
				if (inp.HasGameFocus())
				{
					focus = 1;
				}
			}
		}
		return focus;
	}

	void EmitOrder(int seq, string verb, string action, string phase, int done, int ok, int pdone)
	{
		string line = "[DSBX_FC_ORDER] tick_ms=" + TickMs().ToString();
		line = line + " seq=" + seq.ToString();
		line = line + " verb=" + verb;
		line = line + " action=" + action;
		line = line + " phase=" + phase;
		line = line + " done=" + done.ToString();
		line = line + " ok=" + ok.ToString();
		line = line + " pdone=" + pdone.ToString();
		line = line + " focus=" + FocusNow().ToString();
		Print(line);
	}

	bool ArmOverride(string action, bool holdKind)
	{
		bool ok = false;
		if (g_Game)
		{
			if (g_Game.GetPlayer())
			{
				PlayerBase pb = PlayerBase.Cast(g_Game.GetPlayer());
				if (pb)
				{
					if (pb.GetInputInterface())
					{
						#ifdef INPUT_OVERRIDE
						if (holdKind)
						{
							ok = pb.GetInputInterface().SyncedOverride(action, 1.0, OverrideInputType.HOLD, false);
						}
						else
						{
							ok = pb.GetInputInterface().SyncedOverride(action, 1.0, OverrideInputType.PRESS, false);
						}
						#endif
					}
				}
			}
		}
		return ok;
	}

	void RemoveOverride(string action)
	{
		if (g_Game)
		{
			if (g_Game.GetPlayer())
			{
				PlayerBase pb = PlayerBase.Cast(g_Game.GetPlayer());
				if (pb)
				{
					if (pb.GetInputInterface())
					{
						#ifdef INPUT_OVERRIDE
						pb.GetInputInterface().SyncedRemoveOverride(action);
						#endif
					}
				}
			}
		}
	}

	int HoldIndex(string action)
	{
		int idx = -1;
		int i = 0;
		while (i < m_Holds.Count())
		{
			if (m_Holds.Get(i) == action)
			{
				idx = i;
			}
			i = i + 1;
		}
		return idx;
	}

	void RunKeyOrder()
	{
		if (m_PulsePhase == 1)
		{
			RemoveOverride(m_PulseAction);
			m_PulseDone = m_PulseDone + 1;
			if (m_PulseDone >= m_PulseTotal)
			{
				m_PulsePhase = 0;
				EmitOrder(m_PulseSeq, "pulses", m_PulseAction, "done", 1, 1, m_PulseDone);
			}
			else
			{
				m_PulsePhase = 2;
			}
			return;
		}
		if (m_PulsePhase == 2)
		{
			ArmOverride(m_PulseAction, false);
			m_PulsePhase = 1;
			return;
		}
		if ((TickMs() - m_LastKeyPollMs) < 30)
		{
			return;
		}
		m_LastKeyPollMs = TickMs();
		string path = "$profile:dsbx_qa_fc.txt";
		if (!FileExist(path))
		{
			return;
		}
		FileHandle fh = OpenFile(path, FileMode.READ);
		if (fh == 0)
		{
			return;
		}
		string order = "";
		FGets(fh, order);
		CloseFile(fh);
		TStringArray parts = new TStringArray();
		order.Split(" ", parts);
		if (parts.Count() != 4)
		{
			return;
		}
		int seq = parts.Get(0).ToInt();
		if (seq <= m_KeySeq)
		{
			return;
		}
		m_KeySeq = seq;
		string verb = parts.Get(1);
		string action = parts.Get(2);
		int count = parts.Get(3).ToInt();
		if (count < 1)
		{
			count = 1;
		}
		int done = 0;
		int ok = 0;
		if (verb == "pulses" || verb == "press")
		{
			if (ArmOverride(action, false))
			{
				ok = 1;
			}
			m_PulseAction = action;
			m_PulseTotal = count;
			m_PulseDone = 0;
			m_PulseSeq = seq;
			m_PulsePhase = 1;
			EmitOrder(seq, verb, action, "armed", 0, ok, 0);
			return;
		}
		if (verb == "hold")
		{
			if (ArmOverride(action, true))
			{
				ok = 1;
			}
			if (HoldIndex(action) < 0)
			{
				m_Holds.Insert(action);
			}
			done = 1;
			EmitOrder(seq, verb, action, "done", done, ok, 1);
			return;
		}
		if (verb == "release")
		{
			RemoveOverride(action);
			int hi = HoldIndex(action);
			if (hi >= 0)
			{
				m_Holds.Remove(hi);
			}
			done = 1;
			ok = 1;
			EmitOrder(seq, verb, action, "done", done, ok, 1);
			return;
		}
		if (verb == "releaseall")
		{
			int i = 0;
			while (i < m_Holds.Count())
			{
				RemoveOverride(m_Holds.Get(i));
				i = i + 1;
			}
			m_Holds.Clear();
			done = 1;
			ok = 1;
			EmitOrder(seq, verb, action, "done", done, ok, 1);
			return;
		}
		EmitOrder(seq, verb, action, "done", 1, 0, 0);
	}

	string MenuSuffix()
	{
		int menuOpen = 0;
		int menuId = -1;
		if (g_Game)
		{
			if (g_Game.GetUIManager())
			{
				UIScriptedMenu menu = g_Game.GetUIManager().GetMenu();
				if (menu)
				{
					menuOpen = 1;
					menuId = menu.GetID();
				}
			}
		}
		string suffix = " menu_open=" + menuOpen.ToString();
		suffix = suffix + " menu_id=" + menuId.ToString();
		return suffix;
	}

	string ExtractCamId(string readJson)
	{
		string result = "";
		string marker = "\"cam_id\":\"";
		int pos = readJson.IndexOf(marker);
		if (pos >= 0)
		{
			int start = pos + marker.Length();
			int end = readJson.IndexOfFrom(start, "\"");
			if (end > start)
			{
				result = readJson.Substring(start, end - start);
			}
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

	string ViewSuffix()
	{
		string suffix = "";
		if (g_Game)
		{
			suffix = suffix + " view=" + Vec3(g_Game.GetCurrentCameraPosition());
			if (g_Game.GetPlayer())
			{
				suffix = suffix + " ppos=" + Vec3(g_Game.GetPlayer().GetPosition());
			}
		}
		return suffix;
	}

	void EmitState()
	{
		int playerAlive = 0;
		if (g_Game)
		{
			if (g_Game.GetPlayer())
			{
				PlayerBase pb = PlayerBase.Cast(g_Game.GetPlayer());
				if (pb)
				{
					if (pb.IsAlive())
					{
						playerAlive = 1;
					}
				}
			}
		}
		int loading = 1;
		if (g_Game)
		{
			if (!g_Game.IsLoading())
			{
				loading = 0;
			}
		}
		int inWorld = 0;
		if (playerAlive == 1 && loading == 0)
		{
			inWorld = 1;
		}
		string stateLine = "[DSBX_FC] kind=state frame=" + m_Frame.ToString();
		stateLine = stateLine + " tick_ms=" + TickMs().ToString();
		stateLine = stateLine + " player_alive=" + playerAlive.ToString();
		stateLine = stateLine + " loading=" + loading.ToString();
		stateLine = stateLine + " in_world=" + inWorld.ToString();
		stateLine = stateLine + " focus=" + FocusNow().ToString();
		stateLine = stateLine + MenuSuffix();
		if (g_Game)
		{
			stateLine = stateLine + " view=" + Vec3(g_Game.GetCurrentCameraPosition());
			stateLine = stateLine + " vdir=" + Vec3(g_Game.GetCurrentCameraDirection());
			if (g_Game.GetPlayer())
			{
				stateLine = stateLine + " ppos=" + Vec3(g_Game.GetPlayer().GetPosition());
			}
		}
		Print(stateLine);
	}

	// DayZ abre el menu de pausa solo cuando la ventana pierde el foco (partida del 2026-12-03 14:22). Se cierra como haria
	// el jugador con Continuar.
	void ClosePauseMenu(MissionGameplay mg)
	{
		if (!mg || !g_Game || !g_Game.GetUIManager())
		{
			return;
		}
		UIScriptedMenu pauseMenu = g_Game.GetUIManager().GetMenu();
		if (pauseMenu && pauseMenu.GetID() == MENU_INGAME)
		{
			mg.Continue();
		}
	}

	void TickFrame(MissionGameplay mg)
	{
		m_Frame = m_Frame + 1;
		ClosePauseMenu(mg);
		RunKeyOrder();
		EmitState();
		string readJson = DSBX_CamEngineRegistry.Get().ReadJson();
		if (readJson == "")
		{
			return;
		}
		bool active = readJson.IndexOf("\"active\":1") >= 0;
		int hudMask = 0;
		int auxMask = 0;
		int freePow = 0;
		int hint = 0;
		DSBX_CamClient camClient = DSBX_CamClient.Cast(DSBX_CamEngineRegistry.Get());
		if (camClient)
		{
			hudMask = camClient.ReadHudFlagsMask();
			auxMask = camClient.ReadAuxVisMask();
			freePow = camClient.DSBX_QA_FC_FreePow();
			if (camClient.DSBX_QA_FC_MarkHintVisible())
			{
				hint = 1;
			}
		}
		int hudVis = 1;
		if ((hudMask & 2099) != 0 && (hudMask & 1024) == 0)
		{
			hudVis = 0;
		}
		int qbVis = 1;
		if ((hudMask & 896) != 0)
		{
			qbVis = 0;
		}
		if (camClient)
		{
			IngameHud hud = camClient.GetIngameHud();
			if (hud)
			{
				IngameHudVisibility vis = hud.GetHudVisibility();
				if (vis)
				{
					hudVis = 0;
					if (vis.IsElementVisible(EHudElement.LHUD_PLAYER))
					{
						hudVis = 1;
					}
					qbVis = 0;
					if (vis.IsElementVisible(EHudElement.QUICKBAR))
					{
						qbVis = 1;
					}
				}
			}
		}
		int ctrl = 0;
		int ctrlMode = -1;
		int exclMenu = 0;
		if (mg)
		{
			if (mg.IsControlDisabled())
			{
				ctrl = 1;
			}
			ctrlMode = mg.GetControlDisabledMode();
			if (mg.IsInputExcludeActive("menu"))
			{
				exclMenu = 1;
			}
		}
		string camId = ExtractCamId(readJson);
		if (!m_HelloDone)
		{
			m_HelloDone = true;
			Print("[DSBX_FC] kind=hello tick_ms=" + TickMs().ToString());
		}
		if (active)
		{
			m_WasActive = true;
			string frameLine = "[DSBX_FC] kind=frame frame=" + m_Frame.ToString();
			frameLine = frameLine + " tick_ms=" + TickMs().ToString();
			frameLine = frameLine + " read=" + readJson;
			frameLine = frameLine + " hud_mask=" + hudMask.ToString();
			frameLine = frameLine + " aux_mask=" + auxMask.ToString();
			frameLine = frameLine + " hud_vis=" + hudVis.ToString();
			frameLine = frameLine + " qb_vis=" + qbVis.ToString();
			frameLine = frameLine + " ctrl=" + ctrl.ToString();
			frameLine = frameLine + " ctrl_mode=" + ctrlMode.ToString();
			frameLine = frameLine + " excl_menu=" + exclMenu.ToString();
			frameLine = frameLine + " cam_id=" + camId;
			frameLine = frameLine + " free_pow=" + freePow.ToString();
			frameLine = frameLine + " hint=" + hint.ToString();
			frameLine = frameLine + " focus=" + FocusNow().ToString();
			frameLine = frameLine + ViewSuffix();
			frameLine = frameLine + MenuSuffix();
			Print(frameLine);
			return;
		}
		bool hudDue = m_WasActive;
		if ((m_Frame - m_LastHudFrame) >= 10)
		{
			hudDue = true;
		}
		if ((TickMs() - m_LastHudTickMs) >= 100)
		{
			hudDue = true;
		}
		if (hudDue)
		{
			m_WasActive = false;
			m_LastHudFrame = m_Frame;
			m_LastHudTickMs = TickMs();
			string hudLine = "[DSBX_FC] kind=hud frame=" + m_Frame.ToString();
			hudLine = hudLine + " tick_ms=" + TickMs().ToString();
			hudLine = hudLine + " hud_mask=" + hudMask.ToString();
			hudLine = hudLine + " aux_mask=" + auxMask.ToString();
			hudLine = hudLine + " hud_vis=" + hudVis.ToString();
			hudLine = hudLine + " qb_vis=" + qbVis.ToString();
			hudLine = hudLine + " ctrl=" + ctrl.ToString();
			hudLine = hudLine + " ctrl_mode=" + ctrlMode.ToString();
			hudLine = hudLine + " excl_menu=" + exclMenu.ToString();
			hudLine = hudLine + " cam_active=0 cam_id=";
			hudLine = hudLine + " free_pow=" + freePow.ToString();
			hudLine = hudLine + " hint=" + hint.ToString();
			hudLine = hudLine + " focus=" + FocusNow().ToString();
			hudLine = hudLine + ViewSuffix();
			hudLine = hudLine + MenuSuffix();
			Print(hudLine);
		}
	}
}

modded class MissionGameplay
{
	ref DSBX_QA_FC_Probe m_DsbxFcProbe;

	override void OnMissionStart()
	{
		super.OnMissionStart();
		m_DsbxFcProbe = new DSBX_QA_FC_Probe();
	}

	override void OnUpdate(float timeslice)
	{
		super.OnUpdate(timeslice);
		if (m_DsbxFcProbe)
		{
			m_DsbxFcProbe.TickFrame(this);
		}
	}

	override void OnMissionFinish()
	{
		m_DsbxFcProbe = null;
		super.OnMissionFinish();
	}
}
