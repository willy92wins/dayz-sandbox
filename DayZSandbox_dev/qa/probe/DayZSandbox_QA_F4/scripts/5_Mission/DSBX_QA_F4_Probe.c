// Sonda QA de cliente para la partida F4 §7 (qa/F4_EVIDENCIA.md §0).
// Solo lectura: no llama a Play/Stop ni toca estado del juego. Mientras la
// camara de DSBX_CamClient esta activa escribe una linea por frame con la
// lectura de DSBX_CamEngineRegistry.Get().ReadJson(), las mascaras de HUD y
// barra rapida (ReadHudFlagsMask/ReadAuxVisMask del propio cliente) y el
// estado de control; fuera de camara emite lineas hud/surface periodicas
// para el HUD previo/posterior y los SurfaceY de las claves de cam-01/02.
// Prefijo unico [DSBX_F4]; tick_ms = GetTickTime()*1000 del cliente, que el
// runner ancla a su reloj monotonico por la hora de llegada de cada linea.
// Control REAL leido del juego, nunca de la camara activa:
// MissionGameplay.IsControlDisabled()
// (P:\scripts\5_mission\mission\missiongameplay.c:1119-1132),
// GetControlDisabledMode() (missiongameplay.c:1147-1150) e
// IsInputExcludeActive("menu") (missiongameplay.c:1135-1138; el grupo "menu"
// lo activa PlayerControlDisable(INPUT_EXCLUDE_ALL) en
// missiongameplay.c:886-895).
// Visibilidad REAL de widgets: IngameHudVisibility.IsElementVisible()
// (P:\scripts\5_mission\gui\ingamehudvisibility.c:110-117), con respaldo por
// mascara segun el criterio vanilla: barra rapida oculta con CUALQUIERA de
// QUICKBAR_HIDE_FLAGS=128|256|512 (ingamehudvisibility.c:42,161-165) y HUD
// oculto con cualquiera de HUD_HIDE_FLAGS=1|2|32|2048 (y VEHICLE=16 en el
// panel izquierdo) salvo INVENTORY_OPEN=1024 (ingamehudvisibility.c:43,138,156).
// Linea kind=state por frame: jugador local vivo y sin pantalla de carga
// (g_Game.GetPlayer()+IsAlive(), missiongameplay.c:385; g_Game.IsLoading(),
// P:\scripts\5_mission\mission\missionmainmenu.c:116).
// Menu abierto (solo lectura, campos nuevos al final de cada linea):
// g_Game.GetUIManager().GetMenu() -> UIScriptedMenu abierto o null, y
// UIScriptedMenu.GetID() -> id entero de ese menu; sin menu, menu_id=-1.

class DSBX_QA_F4_Probe : Managed
{
	int m_Frame;
	bool m_HelloDone;
	bool m_WasActive;
	int m_LastHudFrame;
	int m_LastHudTickMs;

	void DSBX_QA_F4_Probe()
	{
		m_Frame = 0;
		m_HelloDone = false;
		m_WasActive = false;
		m_LastHudFrame = 0;
		m_LastHudTickMs = -1000;
	}

	int TickMs()
	{
		if (!g_Game)
		{
			return 0;
		}
		return (int)(g_Game.GetTickTime() * 1000.0);
	}

	string MenuSuffix()
	{
		int menuOpen = 0;
		int menuId = -1;
		if (g_Game && g_Game.GetUIManager())
		{
			UIScriptedMenu menu = g_Game.GetUIManager().GetMenu();
			if (menu)
			{
				menuOpen = 1;
				menuId = menu.GetID();
			}
		}
		return " menu_open=" + menuOpen.ToString() + " menu_id=" + menuId.ToString();
	}

	string ExtractCamId(string readJson)
	{
		string marker = "\"cam_id\":\"";
		int pos = readJson.IndexOf(marker);
		if (pos < 0)
		{
			return "";
		}
		int start = pos + marker.Length();
		int end = readJson.IndexOfFrom(start, "\"");
		if (end <= start)
		{
			return "";
		}
		return readJson.Substring(start, end - start);
	}

	void EmitSurface(string camId, int k, float x, float z)
	{
		float sy = 0.0;
		if (g_Game)
		{
			sy = g_Game.SurfaceY(x, z);
		}
		string line = "[DSBX_F4] kind=surface cam=" + camId;
		line = line + " k=" + k.ToString();
		line = line + " x=" + x.ToString();
		line = line + " z=" + z.ToString();
		line = line + " sy=" + sy.ToString();
		line = line + " tick_ms=" + TickMs().ToString();
		Print(line);
	}

	void EmitSurfaces()
	{
		EmitSurface("cam-01", 0, 6110.0, 7580.0);
		EmitSurface("cam-02", 0, 6154.0, 7610.0);
		EmitSurface("cam-02", 1, 6168.0, 7614.0);
		EmitSurface("cam-02", 2, 6182.0, 7620.0);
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
		string stateLine = "[DSBX_F4] kind=state frame=" + m_Frame.ToString();
		stateLine = stateLine + " tick_ms=" + TickMs().ToString();
		stateLine = stateLine + " player_alive=" + playerAlive.ToString();
		stateLine = stateLine + " loading=" + loading.ToString();
		stateLine = stateLine + " in_world=" + inWorld.ToString();
		stateLine = stateLine + MenuSuffix();
		// Vista real del motor y posicion del jugador: dicen si, al soltar la camara, la vista vuelve al jugador
		// (P:\scripts\3_game\global\game.c:731-732).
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

	// El diagnostico pide abrir o cerrar el menu de pausa con un fichero en el perfil. Llama a las mismas funciones que la
	// tecla Esc (MissionGameplay.Pause/Continue, missiongameplay.c:677-704) sin depender del foco ni del teclado.
	void PollMenuCommand(MissionGameplay mg)
	{
		if (!mg || (m_Frame % 5) != 0 || !FileExist("$profile:dsbx_f4_menu.txt"))
		{
			return;
		}
		DeleteFile("$profile:dsbx_f4_menu.txt");
		if (g_Game.GetUIManager().GetMenu())
		{
			Print("[DSBX_F4_MENU] continue tick_ms=" + TickMs().ToString());
			mg.Continue();
			return;
		}
		Print("[DSBX_F4_MENU] pause tick_ms=" + TickMs().ToString());
		mg.Pause();
	}

	string Vec3(vector v)
	{
		string s = v[0].ToString();
		s = s + "," + v[1].ToString();
		s = s + "," + v[2].ToString();
		return s;
	}

	void TickFrame(MissionGameplay mg)
	{
		m_Frame = m_Frame + 1;
		PollMenuCommand(mg);
		EmitState(mg);
		string readJson = DSBX_CamEngineRegistry.Get().ReadJson();
		if (readJson == "")
		{
			return;
		}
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
			Print("[DSBX_F4] kind=hello tick_ms=" + TickMs().ToString());
			EmitSurfaces();
		}
		if (active)
		{
			m_WasActive = true;
			string frameLine = "[DSBX_F4] kind=frame frame=" + m_Frame.ToString();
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
			Print(frameLine);
			return;
		}
		// Primer frame inactivo tras camara activa siempre; despues cada
		// 10 frames o cada 100 ms, lo que llegue antes (a <40 fps el solo
		// conteo de frames dejaria huecos de mas de 250 ms).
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
			string hudLine = "[DSBX_F4] kind=hud frame=" + m_Frame.ToString();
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
			Print(hudLine);
		}
		if ((m_Frame % 60) == 0)
		{
			EmitSurfaces();
		}
	}
}

modded class MissionGameplay
{
	ref DSBX_QA_F4_Probe m_DsbxF4Probe;

	override void OnMissionStart()
	{
		super.OnMissionStart();
		m_DsbxF4Probe = new DSBX_QA_F4_Probe();
	}

	override void OnUpdate(float timeslice)
	{
		super.OnUpdate(timeslice);
		if (m_DsbxF4Probe)
		{
			m_DsbxF4Probe.TickFrame(this);
		}
	}

	override void OnMissionFinish()
	{
		m_DsbxF4Probe = null;
		super.OnMissionFinish();
	}
}
