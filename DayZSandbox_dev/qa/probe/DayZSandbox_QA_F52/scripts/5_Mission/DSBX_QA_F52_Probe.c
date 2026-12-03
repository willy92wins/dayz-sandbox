// Sonda QA de cliente para la partida F5.2 (qa/F52_EVIDENCIA.md §0, §2.1).
// Solo lectura: no llama a Play/Stop ni toca estado del juego. Mismas
// lineas por frame que la sonda F4 ([DSBX_F4] en
// qa/probe/DayZSandbox_QA_F4/scripts/5_Mission/DSBX_QA_F4_Probe.c), con
// prefijo unico [DSBX_F52], mas chat_open por frame.
// Control REAL: MissionGameplay.IsControlDisabled()
// (P:\scripts\5_mission\mission\missiongameplay.c:1119-1132),
// GetControlDisabledMode() (missiongameplay.c:1147-1150) e
// IsInputExcludeActive("menu") (missiongameplay.c:1135-1138).
// Visibilidad REAL: IngameHudVisibility.IsElementVisible()
// (P:\scripts\5_mission\gui\ingamehudvisibility.c:110-117), con respaldo
// por mascara (ingamehudvisibility.c:42-43,138,156,161-165).
// Chat abierto REAL: UIManager.IsMenuOpen(MENU_CHAT_INPUT)
// (P:\scripts\3_game\tools\uimanager.c:154-157), con
// MENU_CHAT_INPUT = 17 (P:\scripts\3_game\constants.c:192); el producto
// usa la misma llamada en DayZSandbox/scripts/5_Mission/DSBX_TakeClient.c:71.
// Vista/posicion: g_Game.GetCurrentCameraPosition()/Direction() y
// g_Game.GetPlayer().GetPosition()
// (P:\scripts\3_game\global\game.c:731-732 y sonda F4:144-148).

class DSBX_QA_F52_Probe : Managed
{
	int m_Frame;
	bool m_HelloDone;
	bool m_WasActive;
	int m_LastHudFrame;
	int m_LastHudTickMs;

	void DSBX_QA_F52_Probe()
	{
		m_Frame = 0;
		m_HelloDone = false;
		m_WasActive = false;
		m_LastHudFrame = 0;
		m_LastHudTickMs = -1000;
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

	string MenuSuffix()
	{
		int menuOpen = 0;
		int menuId = -1;
		int chatOpen = 0;
		if (g_Game && g_Game.GetUIManager())
		{
			UIScriptedMenu menu = g_Game.GetUIManager().GetMenu();
			if (menu)
			{
				menuOpen = 1;
				menuId = menu.GetID();
			}
			if (g_Game.GetUIManager().IsMenuOpen(MENU_CHAT_INPUT))
			{
				chatOpen = 1;
			}
		}
		string suffix = " menu_open=" + menuOpen.ToString();
		suffix = suffix + " menu_id=" + menuId.ToString();
		suffix = suffix + " chat_open=" + chatOpen.ToString();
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

	void EmitState(MissionGameplay mg)
	{
		int playerAlive = 0;
		if (g_Game && g_Game.GetPlayer())
		{
			PlayerBase pb = PlayerBase.Cast(g_Game.GetPlayer());
			if (pb && pb.IsAlive())
			{
				playerAlive = 1;
			}
		}
		int loading = 1;
		if (g_Game && !g_Game.IsLoading())
		{
			loading = 0;
		}
		int inWorld = 0;
		if (playerAlive == 1 && loading == 0)
		{
			inWorld = 1;
		}
		string stateLine = "[DSBX_F52] kind=state frame=" + m_Frame.ToString();
		stateLine = stateLine + " tick_ms=" + TickMs().ToString();
		stateLine = stateLine + " player_alive=" + playerAlive.ToString();
		stateLine = stateLine + " loading=" + loading.ToString();
		stateLine = stateLine + " in_world=" + inWorld.ToString();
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
		Print("" + stateLine);
	}

	// Diagnostico de teclado: una linea por frame solo mientras Fin o Intro esten pulsadas, o su accion salte.
	void EmitKeys()
	{
		if (!g_Game || !g_Game.GetInput())
		{
			return;
		}
		Input inp = g_Game.GetInput();
		int rawEnd = KeyState(KeyCode.KC_END);
		int rawRet = KeyState(KeyCode.KC_RETURN);
		int actStop = 0;
		if (inp.LocalPress("UADsbxTakeStop"))
		{
			actStop = 1;
		}
		int actStopNoFocus = 0;
		if (inp.LocalPress("UADsbxTakeStop", false))
		{
			actStopNoFocus = 1;
		}
		int actChat = 0;
		if (inp.LocalPress("UAChat", false))
		{
			actChat = 1;
		}
		if (rawEnd == 0 && rawRet == 0 && actStop == 0 && actStopNoFocus == 0 && actChat == 0)
		{
			return;
		}
		int focusB = 0;
		if (inp.HasGameFocus())
		{
			focusB = 1;
		}
		string keyLine = "[DSBX_F52_KEY] tick_ms=" + TickMs().ToString();
		keyLine = keyLine + " raw_end=" + rawEnd.ToString() + " raw_ret=" + rawRet.ToString();
		keyLine = keyLine + " stop=" + actStop.ToString() + " stop_nofocus=" + actStopNoFocus.ToString();
		keyLine = keyLine + " chat=" + actChat.ToString() + " game_focus=" + focusB.ToString();
		Print("" + keyLine);
	}

	void TickFrame(MissionGameplay mg)
	{
		EmitKeys();
		m_Frame = m_Frame + 1;
		EmitState(mg);
		string readJson = DSBX_CamEngineRegistry.Get().ReadJson();
		if (readJson != "")
		{
			bool active = readJson.IndexOf("\"active\":1") >= 0;
			int hudMask = 0;
			int auxMask = 0;
			DSBX_CamClient camClient = DSBX_CamClient.Cast(DSBX_CamEngineRegistry.Get());
			if (camClient)
			{
				hudMask = camClient.ReadHudFlagsMask();
				auxMask = camClient.ReadAuxVisMask();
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
				Print("[DSBX_F52] kind=hello tick_ms=" + TickMs().ToString());
			}
			if (active)
			{
				m_WasActive = true;
				string frameLine = "[DSBX_F52] kind=frame frame=" + m_Frame.ToString();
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
				frameLine = frameLine + MenuSuffix();
				Print("" + frameLine);
			}
			else
			{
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
					string hudLine = "[DSBX_F52] kind=hud frame=" + m_Frame.ToString();
					hudLine = hudLine + " tick_ms=" + TickMs().ToString();
					hudLine = hudLine + " hud_mask=" + hudMask.ToString();
					hudLine = hudLine + " aux_mask=" + auxMask.ToString();
					hudLine = hudLine + " hud_vis=" + hudVis.ToString();
					hudLine = hudLine + " qb_vis=" + qbVis.ToString();
					hudLine = hudLine + " ctrl=" + ctrl.ToString();
					hudLine = hudLine + " ctrl_mode=" + ctrlMode.ToString();
					hudLine = hudLine + " excl_menu=" + exclMenu.ToString();
					hudLine = hudLine + " cam_active=0 cam_id=";
					hudLine = hudLine + MenuSuffix();
					Print("" + hudLine);
				}
			}
		}
	}
}

modded class MissionGameplay
{
	ref DSBX_QA_F52_Probe m_DsbxF52Probe;

	override void OnMissionStart()
	{
		super.OnMissionStart();
		m_DsbxF52Probe = new DSBX_QA_F52_Probe();
	}

	override void OnUpdate(float timeslice)
	{
		super.OnUpdate(timeslice);
		if (m_DsbxF52Probe)
		{
			m_DsbxF52Probe.TickFrame(this);
		}
	}

	override void OnMissionFinish()
	{
		m_DsbxF52Probe = null;
		super.OnMissionFinish();
	}
}
