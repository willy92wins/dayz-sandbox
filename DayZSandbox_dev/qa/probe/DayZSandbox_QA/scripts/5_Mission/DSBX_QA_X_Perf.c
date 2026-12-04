// DSBX_QA_X_Perf.c - S-perf server-only extension (F0.3).
// Prefix perf_, no RPC. Ordered member arrays use RemoveOrdered (rule E3).

class DSBX_QA_PerfEntity : Managed
{
	int m_Kind;
	int m_Role;
	int m_SceneIdx;
	Object m_Ref;
	Object m_Owner;
	float m_BaseX;
	float m_BaseY;
	float m_BaseZ;
	float m_Phase;
	float m_LastX;
	float m_LastZ;
	float m_CumDispM;
	float m_StepDispM;
	int m_WpLegs;
	int m_LastCorner;
	int m_LegDestSeen;
	int m_EmoteActiveTicksN;
	int m_EmoteCompletionsN;
	bool m_EmoteWasActive;
	int m_EmotePlayingB;
	int m_EmotePendingB;
	int m_EmoteCbIdN;
	int m_EmoteCbStateN;

	void DSBX_QA_PerfEntity()
	{
		m_Kind = 0;
		m_Role = 0;
		m_SceneIdx = 0;
		m_Ref = null;
		m_Owner = null;
		m_BaseX = 0.0;
		m_BaseY = 0.0;
		m_BaseZ = 0.0;
		m_Phase = 0.0;
		m_LastX = 0.0;
		m_LastZ = 0.0;
		m_CumDispM = 0.0;
		m_StepDispM = 0.0;
		m_WpLegs = 0;
		m_LastCorner = -1;
		m_LegDestSeen = 0;
		m_EmoteActiveTicksN = 0;
		m_EmoteCompletionsN = 0;
		m_EmoteWasActive = false;
		m_EmotePlayingB = 0;
		m_EmotePendingB = 0;
		m_EmoteCbIdN = 0;
		m_EmoteCbStateN = 0;
	}
}

class DSBX_QA_X_Perf : DSBX_QA_Ext
{
	static const int FLAGS_OBJ = 12583972;
	static const int FLAGS_AI = 12586020;
	static const int EMOTE_CLAP_ID = 39;
	static const int EMOTE_CB_CLAP = 1101;
	static const float CREATURE_SWAY_M = 1.5;
	static const float CREATURE_PERIOD_S = 7.0;
	static const float ROAM_RADIUS_M = 6.0;
	static const int SNAP_PAGE_ROWS = 15;
	static const int WINDOW_ROWS = 61;
	static const float ROAM_MIN_STEP_M = 0.05;
	static const float CREATURE_MIN_STEP_M = 0.01;
	static const float WARDROBE_PER_ACTOR = 5.0;
	static const float PI2 = 6.283185307179586;

	protected ref array<ref DSBX_QA_PerfEntity> m_Entities;
	protected ref array<string> m_NoScol;
	protected ref array<string> m_WindowNcol;
	protected ref array<string> m_SnapNcol;
	protected bool m_PreflightDone;
	protected string m_CycleId;
	protected Object m_Director;
	protected int m_DirectorOrigAllowB;
	protected int m_DirectorAllowB;
	protected bool m_DirectorValid;
	protected string m_CurrentStepId;
	protected string m_ModsetSig;
	protected string m_LoadedAddonsCsv;
	protected int m_PatchesTotalN;
	protected float m_CenterX;
	protected float m_CenterZ;
	protected float m_ClearRadius;
	protected int m_NextSceneIdx;
	protected bool m_SamplerActive;
	protected string m_SamplerJobId;
	protected string m_SamplerFault;
	protected string m_SamplerStepId;
	protected string m_SamplerSig;
	protected float m_StartTickMs;
	protected int m_StartFrame;
	protected float m_WarmupMs;
	protected float m_DurationMs;
	protected float m_SampleStepMs;
	protected int m_RowsEmitted;
	protected bool m_SampleStartedB;
	protected float m_NextSampleMs;
	protected float m_DtsumMs;
	protected float m_PrevFrame;
	protected float m_PrevTickMs;
	protected float m_LastRowFrame;
	protected float m_LastRowTickMs;
	protected float m_LastRowDtsumMs;
	protected bool m_ForeignInjectedB;
	protected Object m_ForeignChest;
	protected Object m_ForeignGarment;
	protected int m_ForeignChestId;
	protected int m_ForeignGarmentId;
	protected int m_ForeignChestContainerN;
	protected int m_ForeignGarmentContainerN;
	protected int m_CensusForeignId;
	// Estimulo N4 (qa_fault=foreign_present): un item ajeno dentro de un contenedor propio.
	// Persiste entre el snapshot previo y el posterior a la rechazo; se borra al siguiente
	// snapshot limpio o al limpiar la escena, para no contaminar el censo ni N6.
	protected Object m_N4ForeignRef;

	void DSBX_QA_X_Perf()
	{
		m_Entities = new array<ref DSBX_QA_PerfEntity>();
		m_NoScol = new array<string>();
		m_WindowNcol = new array<string>();
		m_SnapNcol = new array<string>();
		m_PreflightDone = false;
		m_CycleId = "";
		m_Director = null;
		m_DirectorOrigAllowB = 0;
		m_DirectorAllowB = 0;
		m_DirectorValid = false;
		m_CurrentStepId = "";
		m_ModsetSig = "";
		m_LoadedAddonsCsv = "";
		m_PatchesTotalN = 0;
		m_CenterX = 7500.0;
		m_CenterZ = 7500.0;
		m_ClearRadius = 65.0;
		m_NextSceneIdx = 1;
		m_SamplerActive = false;
		m_SamplerJobId = "";
		m_SamplerFault = "";
		m_SamplerStepId = "";
		m_SamplerSig = "";
		m_StartTickMs = 0.0;
		m_StartFrame = 0;
		m_WarmupMs = 0.0;
		m_DurationMs = 0.0;
		m_SampleStepMs = 0.0;
		m_RowsEmitted = 0;
		m_SampleStartedB = false;
		m_NextSampleMs = 0.0;
		m_DtsumMs = 0.0;
		m_PrevFrame = 0.0;
		m_PrevTickMs = 0.0;
		m_LastRowFrame = 0.0;
		m_LastRowTickMs = 0.0;
		m_LastRowDtsumMs = 0.0;
		m_ForeignInjectedB = false;
		m_ForeignChest = null;
		m_ForeignGarment = null;
		m_ForeignChestId = 0;
		m_ForeignGarmentId = 0;
		m_ForeignChestContainerN = 0;
		m_ForeignGarmentContainerN = 0;
		m_CensusForeignId = 0;
		m_N4ForeignRef = null;
		InitColumns();
	}

	protected void InitColumns()
	{
		m_WindowNcol.Insert("seq_n");
		m_WindowNcol.Insert("frame");
		m_WindowNcol.Insert("tick_ms");
		m_WindowNcol.Insert("dtsum_ms");
		m_WindowNcol.Insert("avg_fps");
		m_WindowNcol.Insert("alive_roots_n");
		m_WindowNcol.Insert("alive_wardrobe_n");
		m_WindowNcol.Insert("roam_disp_step_m");
		m_WindowNcol.Insert("roam_min_step_m");
		m_WindowNcol.Insert("emote_active_actors_n");
		m_WindowNcol.Insert("emote_cb_cmd1101_actors_n");
		m_WindowNcol.Insert("creatures_moved_step_n");
		m_WindowNcol.Insert("creatures_min_step_m");
		m_SnapNcol.Insert("entity_idx_n");
		m_SnapNcol.Insert("kind_code_n");
		m_SnapNcol.Insert("role_code_n");
		m_SnapNcol.Insert("alive_b");
		m_SnapNcol.Insert("wardrobe_n");
		m_SnapNcol.Insert("ai_agent_b");
		m_SnapNcol.Insert("pos_x_m");
		m_SnapNcol.Insert("pos_y_m");
		m_SnapNcol.Insert("pos_z_m");
		m_SnapNcol.Insert("cum_disp_m");
		m_SnapNcol.Insert("wp_legs_n");
		m_SnapNcol.Insert("emote_playing_b");
		m_SnapNcol.Insert("emote_pending_b");
		m_SnapNcol.Insert("emote_cb_id_n");
		m_SnapNcol.Insert("emote_cb_state_n");
		m_SnapNcol.Insert("emote_active_ticks_n");
		m_SnapNcol.Insert("emote_completions_n");
		m_SnapNcol.Insert("foreign_content_b");
	}

	override void Init(DSBX_QA_Probe probe)
	{
		super.Init(probe);
	}

	override bool Handles(string verb, string role)
	{
		if (verb == "perf_preflight")
		{
			return true;
		}
		if (verb == "perf_step_apply")
		{
			return true;
		}
		if (verb == "perf_window_start")
		{
			return true;
		}
		if (verb == "perf_snap")
		{
			return true;
		}
		if (verb == "perf_budget_check")
		{
			return true;
		}
		return false;
	}

	override void OnStartOp(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string verb = op.verb;
		if (m_Probe.GetRole() != "server")
		{
			if (verb == "perf_snap" && m_Probe.GetOpFault() == "allow_client_perf")
			{
				DoSnapClient(op, args, res);
				return;
			}
			Reject(res, "wrong_role:client");
			return;
		}
		if (verb == "perf_preflight")
		{
			DoPreflight(op, args, res);
			return;
		}
		if (verb == "perf_step_apply")
		{
			DoStepApply(op, args, res);
			return;
		}
		if (verb == "perf_window_start")
		{
			DoWindowStart(op, args, res);
			return;
		}
		if (verb == "perf_snap")
		{
			DoSnap(op, args, res);
			return;
		}
		if (verb == "perf_budget_check")
		{
			DoBudget(op, args, res);
			return;
		}
		Reject(res, "unknown_verb");
	}

	// N6, cierre del banco: los dos Rag ajenos los quita esta orden, que hace de mano de fuera. A mano no se puede: DayZ no
	// ensena el inventario de un personaje vivo y uno de los Rag va en una prenda del actor (decision de Guillermo,
	// 2026-12-03). No pasa por el puente ni por la limpieza: el oraculo sigue juzgando solo el estado del mundo.
	protected void RetireForeignIfOrdered()
	{
		if (!m_ForeignInjectedB)
		{
			return;
		}
		string path = "$profile:dsbx_qa_retira.txt";
		if (!FileExist(path))
		{
			return;
		}
		DeleteFile(path);
		int removed = 0;
		if (m_ForeignChest && IsEntityAlive(m_ForeignChest))
		{
			g_Game.ObjectDelete(m_ForeignChest);
			removed = removed + 1;
		}
		if (m_ForeignGarment && IsEntityAlive(m_ForeignGarment))
		{
			g_Game.ObjectDelete(m_ForeignGarment);
			removed = removed + 1;
		}
		m_Probe.Log("foreign_retired n=" + removed.ToString());
	}

	override void OnTick(float timeslice)
	{
		RetireForeignIfOrdered();
		if (!m_SamplerActive)
		{
			DriveScene(timeslice);
			return;
		}
		if (m_Jobs.GetState(m_SamplerJobId) != "running")
		{
			m_SamplerActive = false;
			return;
		}
		if (m_Jobs.IsDeadmanTripped(m_SamplerJobId))
		{
			m_Jobs.EndJob(m_SamplerJobId, "failed", "lease_expired");
			m_SamplerActive = false;
			return;
		}
		m_DtsumMs = m_DtsumMs + timeslice * 1000.0;
		DriveScene(timeslice);
		float tickMs = m_Probe.NowMs();
		if (!m_SampleStartedB)
		{
			if (tickMs - m_StartTickMs < m_WarmupMs)
			{
				return;
			}
			m_SampleStartedB = true;
			m_NextSampleMs = tickMs;
		}
		if (tickMs >= m_NextSampleMs)
		{
			EmitRow();
			float stepMs = m_SampleStepMs;
			if (m_SamplerFault == "clustered_samples")
			{
				if ((m_RowsEmitted % 2) == 1)
				{
					stepMs = 100.0;
				}
				else
				{
					stepMs = 1900.0;
				}
			}
			else if (m_SamplerFault == "spaced_polls")
			{
				stepMs = 2000.0;
			}
			// +1 ms de guarda: con FPS muy altos (base sin carga) la deriva por fotograma es ~0,3 ms y la resta de
			// ticks float32 (~3e5 ms, paso 0,03 ms) puede dar 59999.97 < 60000 (partida real #8: PRF-03 base).
			m_NextSampleMs = tickMs + stepMs + 1.0;
		}
	}

	override void OnJobEnd(string job_id, string state, string reason)
	{
		if (job_id != m_SamplerJobId)
		{
			return;
		}
		m_SamplerActive = false;
		m_SamplerJobId = "";
		m_SamplerFault = "";
		m_SamplerStepId = "";
		m_SamplerSig = "";
		m_RowsEmitted = 0;
		m_SampleStartedB = false;
		m_NextSampleMs = 0.0;
		m_DtsumMs = 0.0;
		m_PrevFrame = 0.0;
		m_PrevTickMs = 0.0;
		m_LastRowFrame = 0.0;
		m_LastRowTickMs = 0.0;
		m_LastRowDtsumMs = 0.0;
	}

	override void OnRpc(PlayerIdentity sender, Object target, int rpc_type, ParamsReadContext ctx)
	{
	}

	override void OnShutdown()
	{
		m_SamplerActive = false;
		m_SamplerJobId = "";
		if (m_DirectorValid && m_Director)
		{
			if (m_DirectorOrigAllowB != 0)
			{
				m_Director.SetAllowDamage(true);
			}
			else
			{
				m_Director.SetAllowDamage(false);
			}
			m_DirectorValid = false;
		}
	}

	protected string GetStrArg(DSBX_QA_Args args, string key, string defVal)
	{
		if (!args || !args.sk || !args.sv)
		{
			return defVal;
		}
		int i = 0;
		while (i < args.sk.Count())
		{
			if (args.sk.Get(i) == key && i < args.sv.Count())
			{
				return args.sv.Get(i);
			}
			i = i + 1;
		}
		return defVal;
	}

	protected float GetNumArg(DSBX_QA_Args args, string key, float defVal)
	{
		if (!args || !args.nk || !args.nv)
		{
			return defVal;
		}
		int i = 0;
		while (i < args.nk.Count())
		{
			if (args.nk.Get(i) == key && i < args.nv.Count())
			{
				return args.nv.Get(i);
			}
			i = i + 1;
		}
		return defVal;
	}

	protected void PutStr(DSBX_QA_Read read, string k, string v)
	{
		read.sk.Insert(k);
		read.sv.Insert(v);
	}

	protected void PutNum(DSBX_QA_Read read, string k, float v)
	{
		read.nk.Insert(k);
		read.nv.Insert(v);
	}

	protected void EnsurePayloadHas(DSBX_QA_Read read)
	{
		int i = 0;
		while (i < read.has.Count())
		{
			if (read.has.Get(i) == "payload")
			{
				return;
			}
			i = i + 1;
		}
		read.has.Insert("payload");
	}

	protected void Reject(DSBX_QA_Result res, string reason)
	{
		res.status = "rejected";
		res.reason = reason;
	}

	protected void Fail(DSBX_QA_Result res, string reason)
	{
		res.status = "error";
		res.reason = reason;
	}

	protected string GetWorldName()
	{
		return g_Game.GetWorldName();
	}

	protected void ComputeModset()
	{
		m_LoadedAddonsCsv = "";
		m_ModsetSig = "";
		m_PatchesTotalN = g_Game.ConfigGetChildrenCount("CfgPatches");
		array<string> names = new array<string>();
		int i = 0;
		while (i < m_PatchesTotalN)
		{
			string name = "";
			g_Game.ConfigGetChildName("CfgPatches", i, name);
			if (name.Length() >= 3 && name.Substring(0, 3) != "DZ_")
			{
				names.Insert(name);
			}
			i = i + 1;
		}
		SortStrings(names);
		int k = 0;
		while (k < names.Count())
		{
			if (k > 0)
			{
				m_LoadedAddonsCsv = m_LoadedAddonsCsv + ",";
			}
			m_LoadedAddonsCsv = m_LoadedAddonsCsv + names.Get(k);
			k = k + 1;
		}
		m_ModsetSig = "world=" + GetWorldName() + ";addons_n=" + names.Count().ToString() + ";patches_n=" + m_PatchesTotalN.ToString();
	}

	protected void SortStrings(array<string> arr)
	{
		int i = 1;
		while (i < arr.Count())
		{
			string key = arr.Get(i);
			int j = i - 1;
			while (j >= 0 && arr.Get(j) > key)
			{
				arr.Set(j + 1, arr.Get(j));
				j = j - 1;
			}
			arr.Set(j + 1, key);
			i = i + 1;
		}
	}

	protected void SplitCsv(string csv, array<string> outArr)
	{
		outArr.Clear();
		if (csv == "")
		{
			return;
		}
		string rest = csv;
		while (rest != "")
		{
			int idx = rest.IndexOf(",");
			if (idx < 0)
			{
				outArr.Insert(rest);
				return;
			}
			outArr.Insert(rest.Substring(0, idx));
			rest = rest.Substring(idx + 1, rest.Length() - idx - 1);
		}
	}

	protected bool FindDirector()
	{
		array<Man> players = new array<Man>();
		g_Game.GetPlayers(players);
		if (!players || players.Count() == 0)
		{
			return false;
		}
		Man dir = players.Get(0);
		if (!dir)
		{
			return false;
		}
		m_Director = dir;
		return true;
	}

	protected bool IsServerPeer()
	{
		return g_Game.IsDedicatedServer() || g_Game.IsServer();
	}

	protected int NetLow(Object obj)
	{
		if (!obj)
		{
			return 0;
		}
		int lo = 0;
		int hi = 0;
		obj.GetNetworkID(lo, hi);
		return lo;
	}

	protected bool IsOwn(Object obj)
	{
		int i = 0;
		while (i < m_Entities.Count())
		{
			DSBX_QA_PerfEntity rec = m_Entities.Get(i);
			if (rec && rec.m_Ref == obj)
			{
				return true;
			}
			i = i + 1;
		}
		return false;
	}

	protected bool IsEntityAlive(Object obj)
	{
		if (!obj)
		{
			return false;
		}
		if (obj.IsPendingDeletion())
		{
			return false;
		}
		EntityAI ent = EntityAI.Cast(obj);
		if (ent && ent.IsSetForDeletion())
		{
			return false;
		}
		if (obj.IsDamageDestroyed())
		{
			return false;
		}
		return true;
	}

	protected bool IsKindAlive(DSBX_QA_PerfEntity rec)
	{
		if (!rec || !IsEntityAlive(rec.m_Ref))
		{
			return false;
		}
		if (rec.m_Kind == 1)
		{
			return rec.m_Ref.IsKindOf("SeaChest");
		}
		if (rec.m_Kind == 2)
		{
			return rec.m_Ref.IsKindOf("ZmbM_CitizenASkinny_Base");
		}
		if (rec.m_Kind == 3)
		{
			return rec.m_Ref.IsKindOf("Animal_CapraHircus_Brown");
		}
		if (rec.m_Kind == 4)
		{
			return rec.m_Ref.IsMan() && (rec.m_Ref.IsKindOf("eAI_SurvivorM_Mirek") || rec.m_Ref.IsKindOf("eAI_SurvivorF_Eva"));
		}
		if (rec.m_Kind == 5)
		{
			EntityAI owner = EntityAI.Cast(rec.m_Owner);
			EntityAI item = EntityAI.Cast(rec.m_Ref);
			if (!owner || !item || !owner.GetInventory())
			{
				return false;
			}
			return owner.GetInventory().HasEntityInInventory(item);
		}
		return false;
	}

	protected int CountAliveRoots()
	{
		int n = 0;
		int i = 0;
		while (i < m_Entities.Count())
		{
			DSBX_QA_PerfEntity rec = m_Entities.Get(i);
			if (rec && rec.m_Kind >= 1 && rec.m_Kind <= 4 && IsKindAlive(rec))
			{
				n = n + 1;
			}
			i = i + 1;
		}
		return n;
	}

	protected int CountAliveWardrobe()
	{
		int n = 0;
		int i = 0;
		while (i < m_Entities.Count())
		{
			DSBX_QA_PerfEntity rec = m_Entities.Get(i);
			if (rec && rec.m_Kind == 5 && IsKindAlive(rec))
			{
				n = n + 1;
			}
			i = i + 1;
		}
		return n;
	}

	protected int CountAliveKind(int kind)
	{
		int n = 0;
		int i = 0;
		while (i < m_Entities.Count())
		{
			DSBX_QA_PerfEntity rec = m_Entities.Get(i);
			if (rec && rec.m_Kind == kind && IsKindAlive(rec))
			{
				n = n + 1;
			}
			i = i + 1;
		}
		return n;
	}

	protected int WardrobeForActor(Object actor)
	{
		int n = 0;
		int i = 0;
		while (i < m_Entities.Count())
		{
			DSBX_QA_PerfEntity rec = m_Entities.Get(i);
			if (rec && rec.m_Kind == 5 && rec.m_Owner == actor && IsKindAlive(rec))
			{
				n = n + 1;
			}
			i = i + 1;
		}
		return n;
	}

	// Contenedores que SÍ sostienen directamente un ítem ajeno (no sus antecesores): el contrato
	// cuenta como skipped_foreign_containers_n el SeaChest y la prenda, y como preserved_ancestors_n
	// el actor que los hace existir.
	protected int ForeignDirectN(Object container)
	{
		EntityAI ent = EntityAI.Cast(container);
		if (!ent || !ent.GetInventory())
		{
			return 0;
		}
		array<EntityAI> items = new array<EntityAI>();
		ent.GetInventory().EnumerateInventory(InventoryTraversalType.PREORDER, items);
		int n = 0;
		int i = 0;
		while (i < items.Count())
		{
			EntityAI child = items.Get(i);
			if (child && child != ent && !child.IsSetForDeletion() && child.GetHierarchyParent() == ent && !IsOwn(child))
			{
				n = n + 1;
			}
			i = i + 1;
		}
		return n;
	}

	protected int ForeignDescendantsN(Object container)
	{
		EntityAI ent = EntityAI.Cast(container);
		if (!ent || !ent.GetInventory())
		{
			return 0;
		}
		array<EntityAI> items = new array<EntityAI>();
		ent.GetInventory().EnumerateInventory(InventoryTraversalType.PREORDER, items);
		int n = 0;
		int i = 0;
		while (i < items.Count())
		{
			EntityAI child = items.Get(i);
			if (child && child != ent && !child.IsSetForDeletion() && !IsOwn(child))
			{
				n = n + 1;
			}
			i = i + 1;
		}
		return n;
	}

	protected void ClearScene(bool restoreDirector, out int deletedRoots, out int deletedChildren, out int skippedContainers, out int preservedAncestors)
	{
		deletedRoots = 0;
		deletedChildren = 0;
		skippedContainers = 0;
		preservedAncestors = 0;
		ClearN4Foreign();
		DSBX_QA_PerfEntity rec;
		if (restoreDirector && m_DirectorValid && m_Director)
		{
			if (m_DirectorOrigAllowB != 0)
			{
				m_Director.SetAllowDamage(true);
			}
			else
			{
				m_Director.SetAllowDamage(false);
			}
			m_DirectorAllowB = m_DirectorOrigAllowB;
			m_DirectorValid = false;
			m_CycleId = "";
		}
		array<bool> preserved = new array<bool>();
		int i = 0;
		while (i < m_Entities.Count())
		{
			preserved.Insert(false);
			i = i + 1;
		}
		array<int> directN = new array<int>();
		i = 0;
		while (i < m_Entities.Count())
		{
			rec = m_Entities.Get(i);
			int d = 0;
			if (rec && rec.m_Ref)
			{
				d = ForeignDirectN(rec.m_Ref);
			}
			directN.Insert(d);
			i = i + 1;
		}
		i = 0;
		while (i < m_Entities.Count())
		{
			rec = m_Entities.Get(i);
			if (!rec || !rec.m_Ref)
			{
				i = i + 1;
				continue;
			}
			int direct = directN.Get(i);
			if (direct > 0)
			{
				if (!preserved.Get(i))
				{
					preserved.Set(i, true);
					skippedContainers = skippedContainers + 1;
				}
			}
			else if (ForeignDescendantsN(rec.m_Ref) > 0)
			{
				if (!preserved.Get(i))
				{
					preserved.Set(i, true);
					preservedAncestors = preservedAncestors + 1;
				}
			}
			i = i + 1;
		}
		i = 0;
		while (i < m_Entities.Count())
		{
			rec = m_Entities.Get(i);
			if (!rec || !rec.m_Ref || directN.Get(i) <= 0)
			{
				i = i + 1;
				continue;
			}
			EntityAI cur = EntityAI.Cast(rec.m_Ref);
			while (cur)
			{
				EntityAI anc = cur.GetHierarchyParent();
				if (!anc)
				{
					break;
				}
				int a = 0;
				while (a < m_Entities.Count())
				{
					DSBX_QA_PerfEntity ancRec = m_Entities.Get(a);
					if (ancRec && ancRec.m_Ref == anc)
					{
						if (!preserved.Get(a))
						{
							preserved.Set(a, true);
						}
						break;
					}
					a = a + 1;
				}
				cur = anc;
			}
			i = i + 1;
		}
		i = 0;
		while (i < m_Entities.Count())
		{
			rec = m_Entities.Get(i);
			if (rec && rec.m_Kind == 4 && !preserved.Get(i) && IsEntityAlive(rec.m_Ref))
			{
				DeleteActorEntity(rec.m_Ref);
				deletedRoots = deletedRoots + 1;
			}
			i = i + 1;
		}
		i = 0;
		while (i < m_Entities.Count())
		{
			rec = m_Entities.Get(i);
			if (rec && rec.m_Kind == 5 && !preserved.Get(i) && IsEntityAlive(rec.m_Ref))
			{
				g_Game.ObjectDelete(rec.m_Ref);
				deletedChildren = deletedChildren + 1;
			}
			i = i + 1;
		}
		i = 0;
		while (i < m_Entities.Count())
		{
			rec = m_Entities.Get(i);
			if (rec && (rec.m_Kind == 2 || rec.m_Kind == 3) && !preserved.Get(i) && IsEntityAlive(rec.m_Ref))
			{
				g_Game.ObjectDelete(rec.m_Ref);
				deletedRoots = deletedRoots + 1;
			}
			i = i + 1;
		}
		i = 0;
		while (i < m_Entities.Count())
		{
			rec = m_Entities.Get(i);
			if (rec && rec.m_Kind == 1 && !preserved.Get(i) && IsEntityAlive(rec.m_Ref))
			{
				g_Game.ObjectDelete(rec.m_Ref);
				deletedRoots = deletedRoots + 1;
			}
			i = i + 1;
		}
		i = m_Entities.Count() - 1;
		while (i >= 0)
		{
			if (!preserved.Get(i))
			{
				m_Entities.RemoveOrdered(i);
			}
			i = i - 1;
		}
		if (m_ForeignChest && !IsEntityAlive(m_ForeignChest))
		{
			m_ForeignChest = null;
			m_ForeignChestId = 0;
			m_ForeignChestContainerN = 0;
		}
		if (m_ForeignGarment && !IsEntityAlive(m_ForeignGarment))
		{
			m_ForeignGarment = null;
			m_ForeignGarmentId = 0;
			m_ForeignGarmentContainerN = 0;
		}
		m_ForeignInjectedB = (m_ForeignChest != null || m_ForeignGarment != null);
	}

	protected bool CensusSeen(array<Object> seen, Object obj)
	{
		int i = 0;
		while (i < seen.Count())
		{
			if (seen.Get(i) == obj)
			{
				return true;
			}
			i = i + 1;
		}
		return false;
	}

	protected void EnsureN4Foreign()
	{
		if (m_N4ForeignRef && IsEntityAlive(m_N4ForeignRef))
		{
			return;
		}
		m_N4ForeignRef = null;
		int i = 0;
		while (i < m_Entities.Count())
		{
			DSBX_QA_PerfEntity rec = m_Entities.Get(i);
			i = i + 1;
			if (!rec || !IsEntityAlive(rec.m_Ref))
			{
				continue;
			}
			if (rec.m_Kind != 1 && rec.m_Kind != 4)
			{
				continue;
			}
			EntityAI cont = EntityAI.Cast(rec.m_Ref);
			if (!cont || !cont.GetInventory())
			{
				continue;
			}
			EntityAI rag = cont.GetInventory().CreateInInventory("Rag");
			if (rag)
			{
				m_N4ForeignRef = rag;
				return;
			}
		}
	}

	protected void ClearN4Foreign()
	{
		if (!m_N4ForeignRef)
		{
			return;
		}
		if (IsEntityAlive(m_N4ForeignRef))
		{
			g_Game.ObjectDelete(m_N4ForeignRef);
		}
		m_N4ForeignRef = null;
	}

	protected void CountCensus(out int dynamicN, out int foreignN, out Object firstForeign)
	{
		dynamicN = 0;
		foreignN = 0;
		firstForeign = null;
		vector center = Vector(m_CenterX, 300.0, m_CenterZ);
		array<Object> objects = new array<Object>();
		array<CargoBase> cargos = new array<CargoBase>();
		g_Game.GetObjectsAtPosition3D(center, m_ClearRadius, objects, cargos);
		// El censo independiente cuenta raices dinamicas (igual que roots_alive_n) y, aparte,
		// la carga ajena inyectada por la sonda (Rag N6/N4), aunque el motor no la devuelva en
		// el array. Los hijos de inventario no suman a dynamicN: los Rag inyectados deben verse
		// como census_foreign_n=2 sin romper dynamic_n in (roots, entities) (_snap_coherence).
		array<Object> seen = new array<Object>();
		int i = 0;
		while (i < objects.Count())
		{
			Object obj = objects.Get(i);
			i = i + 1;
			if (!obj)
			{
				continue;
			}
			if (m_Director && obj == m_Director)
			{
				continue;
			}
			EntityAI ent = EntityAI.Cast(obj);
			if (ent && m_Director && ent.GetHierarchyRootPlayer() == m_Director)
			{
				continue;
			}
			bool knownForeign = false;
			if (m_N4ForeignRef && IsEntityAlive(m_N4ForeignRef) && obj == m_N4ForeignRef)
				knownForeign = true;
			if (m_ForeignChest && IsEntityAlive(m_ForeignChest) && obj == m_ForeignChest)
				knownForeign = true;
			if (m_ForeignGarment && IsEntityAlive(m_ForeignGarment) && obj == m_ForeignGarment)
				knownForeign = true;
			if (knownForeign)
			{
				if (!CensusSeen(seen, obj))
				{
					seen.Insert(obj);
					foreignN = foreignN + 1;
					if (!firstForeign)
					{
						firstForeign = obj;
					}
				}
				continue;
			}
			if (ent && ent.GetHierarchyParent())
			{
				// Hijo de inventario (p.ej. prenda por defecto del actor): no es raiz ni carga
				// ajena de la sonda; contarlo aqui daria foreign>0 en snapshots limpios.
				continue;
			}
			bool dynamic = obj.IsMan() || obj.IsDayZCreature() || obj.IsItemBase();
			if (!dynamic)
			{
				continue;
			}
			dynamicN = dynamicN + 1;
			if (!CensusSeen(seen, obj))
			{
				seen.Insert(obj);
			}
			if (!IsOwn(obj))
			{
				foreignN = foreignN + 1;
				if (!firstForeign)
				{
					firstForeign = obj;
				}
			}
		}
		// Carga inyectada que el motor no enumera como objeto suelto: se cuenta por identidad.
		if (m_N4ForeignRef && IsEntityAlive(m_N4ForeignRef) && !CensusSeen(seen, m_N4ForeignRef))
		{
			seen.Insert(m_N4ForeignRef);
			foreignN = foreignN + 1;
			if (!firstForeign)
			{
				firstForeign = m_N4ForeignRef;
			}
		}
		if (m_ForeignChest && IsEntityAlive(m_ForeignChest) && !CensusSeen(seen, m_ForeignChest))
		{
			seen.Insert(m_ForeignChest);
			foreignN = foreignN + 1;
			if (!firstForeign)
			{
				firstForeign = m_ForeignChest;
			}
		}
		if (m_ForeignGarment && IsEntityAlive(m_ForeignGarment) && !CensusSeen(seen, m_ForeignGarment))
		{
			seen.Insert(m_ForeignGarment);
			foreignN = foreignN + 1;
			if (!firstForeign)
			{
				firstForeign = m_ForeignGarment;
			}
		}
	}

	protected DSBX_QA_X_Actor ActorExt()
	{
		if (!m_Probe || !m_Probe.m_Exts)
		{
			return null;
		}
		int i = 0;
		while (i < m_Probe.m_Exts.Count())
		{
			DSBX_QA_X_Actor actorExt = DSBX_QA_X_Actor.Cast(m_Probe.m_Exts.Get(i));
			if (actorExt)
			{
				return actorExt;
			}
			i = i + 1;
		}
		return null;
	}

	protected void DeleteActorEntity(Object obj)
	{
		DSBX_QA_X_Actor actorExt = ActorExt();
		PlayerBase pb = PlayerBase.Cast(obj);
		if (actorExt && pb && actorExt.BenchActorRelease(pb))
		{
			return;
		}
		g_Game.ObjectDelete(obj);
	}

	protected Object RegisterRoot(Object obj, float x, float y, float z, int kind, int role, int ordinal)
	{
		if (!obj)
		{
			return null;
		}
		vector pos = Vector(x, y, z);
		obj.SetPosition(pos);
		obj.SetOrientation(Vector(0.0, 0.0, 0.0));
		// El banco no mide combate: ningún root puede morir (cruce zombi/animal o IA) durante la ventana.
		obj.SetAllowDamage(false);
		DSBX_QA_PerfEntity rec = new DSBX_QA_PerfEntity();
		rec.m_Kind = kind;
		rec.m_Role = role;
		rec.m_SceneIdx = m_NextSceneIdx;
		m_NextSceneIdx = m_NextSceneIdx + 1;
		rec.m_Ref = obj;
		rec.m_BaseX = x;
		rec.m_BaseY = y;
		rec.m_BaseZ = z;
		rec.m_Phase = (float)ordinal * 0.9;
		rec.m_LastX = x;
		rec.m_LastZ = z;
		m_Entities.Insert(rec);
		return obj;
	}

	protected Object SpawnRoot(string cls, float x, float y, float z, int flags, int kind, int role, int ordinal)
	{
		vector pos = Vector(x, y, z);
		Object obj = g_Game.CreateObjectEx(cls, pos, flags);
		if (!obj)
		{
			return null;
		}
		return RegisterRoot(obj, x, y, z, kind, role, ordinal);
	}

	protected void PinObjects()
	{
		// SeaChest es física con ECE_PLACE_ON_SURFACE: tras asentarse puede derivar lateralmente.
		// La identidad contractual es (x,z) exacta de spawn; se reafirma en cada tick y antes de leer.
		int i = 0;
		while (i < m_Entities.Count())
		{
			DSBX_QA_PerfEntity rec = m_Entities.Get(i);
			if (rec && rec.m_Kind == 1 && rec.m_Ref && IsEntityAlive(rec.m_Ref))
			{
				rec.m_Ref.SetPosition(Vector(rec.m_BaseX, rec.m_BaseY, rec.m_BaseZ));
			}
			i = i + 1;
		}
	}

	protected void SpawnWardrobe(Object actor, int actorOrdinal, int count)
	{
		EntityAI actorEnt = EntityAI.Cast(actor);
		if (!actorEnt || !actorEnt.GetInventory())
		{
			return;
		}
		array<string> classes = new array<string>();
		classes.Insert("Jeans_Blue");
		classes.Insert("TShirt_Beige");
		classes.Insert("AthleticShoes_Blue");
		classes.Insert("BaseballCap_Blue");
		classes.Insert("WorkingGloves_Brown");
		vector actorPos = actor.GetPosition();
		int i = 0;
		while (i < classes.Count() && i < count)
		{
			EntityAI item = actorEnt.GetInventory().CreateInInventory(classes.Get(i));
			if (item)
			{
				DSBX_QA_PerfEntity rec = new DSBX_QA_PerfEntity();
				rec.m_Kind = 5;
				rec.m_Role = 0;
				rec.m_SceneIdx = m_NextSceneIdx;
				m_NextSceneIdx = m_NextSceneIdx + 1;
				rec.m_Ref = item;
				rec.m_Owner = actor;
				rec.m_BaseX = actorPos[0];
				rec.m_BaseY = actorPos[1];
				rec.m_BaseZ = actorPos[2];
				rec.m_LastX = actorPos[0];
				rec.m_LastZ = actorPos[2];
				m_Entities.Insert(rec);
			}
			i = i + 1;
		}
	}

	protected void DriveScene(float timeslice)
	{
		float dx;
		float dz;
		float d;
		float nowS = m_Probe.NowMs() / 1000.0;
		DSBX_QA_X_Actor actorExtTick = ActorExt();
		PinObjects();
		int i = 0;
		while (i < m_Entities.Count())
		{
			DSBX_QA_PerfEntity rec = m_Entities.Get(i);
			if (!rec || !rec.m_Ref)
			{
				i = i + 1;
				continue;
			}
			if (rec.m_Kind == 2 || rec.m_Kind == 3)
			{
				float offset = Math.Sin((nowS / CREATURE_PERIOD_S) * PI2 + rec.m_Phase) * CREATURE_SWAY_M;
				float nx = rec.m_BaseX + offset;
				float nz = rec.m_BaseZ;
				vector np = Vector(nx, rec.m_BaseY, nz);
				rec.m_Ref.SetPosition(np);
				dx = nx - rec.m_LastX;
				dz = nz - rec.m_LastZ;
				d = Math.Sqrt(dx * dx + dz * dz);
				rec.m_StepDispM = rec.m_StepDispM + d;
				rec.m_CumDispM = rec.m_CumDispM + d;
				rec.m_LastX = nx;
				rec.m_LastZ = nz;
			}
			else if (rec.m_Kind == 4)
			{
				vector pos = rec.m_Ref.GetPosition();
				dx = pos[0] - rec.m_LastX;
				dz = pos[2] - rec.m_LastZ;
				d = Math.Sqrt(dx * dx + dz * dz);
				rec.m_StepDispM = rec.m_StepDispM + d;
				rec.m_CumDispM = rec.m_CumDispM + d;
				rec.m_LastX = pos[0];
				rec.m_LastZ = pos[2];
				if (rec.m_Role == 1)
				{
					// wp_legs_n = dest_reached de la ejecucion ROAM del actor (decision Auditor 30-nov (d)).
					int destNow = -1;
					if (actorExtTick)
					{
						destNow = actorExtTick.RoamDestReached(PlayerBase.Cast(rec.m_Ref));
					}
					if (destNow > rec.m_LegDestSeen)
					{
						rec.m_WpLegs = rec.m_WpLegs + (destNow - rec.m_LegDestSeen);
					}
					if (destNow >= 0)
					{
						rec.m_LegDestSeen = destNow;
					}
				}
				else if (rec.m_Role == 2)
				{
					UpdateEmote(rec);
				}
			}
			i = i + 1;
		}
	}

	protected void UpdateEmote(DSBX_QA_PerfEntity rec)
	{
		rec.m_EmotePlayingB = 0;
		rec.m_EmotePendingB = 0;
		rec.m_EmoteCbIdN = 0;
		rec.m_EmoteCbStateN = 0;
		PlayerBase pb = PlayerBase.Cast(rec.m_Ref);
		if (!pb)
		{
			return;
		}
		EmoteManager em = pb.GetEmoteManager();
		if (!em)
		{
			return;
		}
		if (em.m_bEmoteIsPlaying)
		{
			rec.m_EmotePlayingB = 1;
		}
		if (em.m_bEmoteIsRequestPending)
		{
			rec.m_EmotePendingB = 1;
		}
		bool active = false;
		if (em.m_Callback)
		{
			rec.m_EmoteCbIdN = em.m_Callback.m_callbackID;
			rec.m_EmoteCbStateN = em.m_Callback.GetState();
			if (rec.m_EmoteCbIdN == EMOTE_CB_CLAP && rec.m_EmoteCbStateN > 0)
			{
				active = true;
			}
		}
		if (active)
		{
			rec.m_EmoteActiveTicksN = rec.m_EmoteActiveTicksN + 1;
			rec.m_EmoteWasActive = true;
		}
		else if (rec.m_EmoteWasActive)
		{
			rec.m_EmoteCompletionsN = rec.m_EmoteCompletionsN + 1;
			rec.m_EmoteWasActive = false;
		}
	}

	protected void EmitRow()
	{
		DSBX_QA_PerfEntity rec;
		float dt;
		int aliveRoots = 0;
		int aliveWardrobe = 0;
		int roamN = 0;
		float roamSum = 0.0;
		float roamMin = 0.0;
		int creatureN = 0;
		int creatureMoved = 0;
		float creatureMin = 0.0;
		int emoteActive = 0;
		int emoteCb = 0;
		int i = 0;
		while (i < m_Entities.Count())
		{
			rec = m_Entities.Get(i);
			if (!rec)
			{
				i = i + 1;
				continue;
			}
			if (rec.m_Kind >= 1 && rec.m_Kind <= 4 && IsKindAlive(rec))
			{
				aliveRoots = aliveRoots + 1;
			}
			if (rec.m_Kind == 5 && IsKindAlive(rec))
			{
				aliveWardrobe = aliveWardrobe + 1;
			}
			if (rec.m_Kind == 4 && rec.m_Role == 1)
			{
				roamN = roamN + 1;
				roamSum = roamSum + rec.m_StepDispM;
				if (roamN == 1 || rec.m_StepDispM < roamMin)
				{
					roamMin = rec.m_StepDispM;
				}
			}
			if (rec.m_Kind == 2 || rec.m_Kind == 3)
			{
				creatureN = creatureN + 1;
				if (rec.m_StepDispM >= CREATURE_MIN_STEP_M)
				{
					creatureMoved = creatureMoved + 1;
				}
				if (creatureN == 1 || rec.m_StepDispM < creatureMin)
				{
					creatureMin = rec.m_StepDispM;
				}
			}
			if (rec.m_Kind == 4 && rec.m_Role == 2)
			{
				if (rec.m_EmotePlayingB == 1)
				{
					emoteActive = emoteActive + 1;
				}
				if (rec.m_EmoteCbIdN == EMOTE_CB_CLAP && rec.m_EmoteCbStateN > 0)
				{
					emoteCb = emoteCb + 1;
				}
			}
			i = i + 1;
		}
		float roamDisp = 0.0;
		if (roamN > 0)
		{
			roamDisp = roamSum / (float)roamN;
		}
		float tickMs = m_Probe.NowMs();
		int frame = m_Probe.m_Frame;
		float avg = 0.0;
		if (m_RowsEmitted == 0)
		{
			dt = tickMs - m_StartTickMs;
			if (dt > 0.0)
			{
				avg = ((float)frame - (float)m_StartFrame) / (dt / 1000.0);
			}
		}
		else
		{
			dt = tickMs - m_PrevTickMs;
			if (dt > 0.0)
			{
				avg = ((float)frame - m_PrevFrame) / (dt / 1000.0);
			}
		}
		m_PrevFrame = (float)frame;
		m_PrevTickMs = tickMs;
		array<float> nvals = new array<float>();
		nvals.Insert(m_RowsEmitted);
		nvals.Insert(frame);
		nvals.Insert(tickMs);
		nvals.Insert(m_DtsumMs);
		nvals.Insert(avg);
		nvals.Insert(aliveRoots);
		nvals.Insert(aliveWardrobe);
		nvals.Insert(roamDisp);
		nvals.Insert(roamMin);
		nvals.Insert(emoteActive);
		nvals.Insert(emoteCb);
		nvals.Insert(creatureMoved);
		nvals.Insert(creatureMin);
		array<string> svals = new array<string>();
		bool ok = m_Jobs.AppendRow(m_SamplerJobId, nvals, svals);
		m_RowsEmitted = m_RowsEmitted + 1;
		i = 0;
		while (i < m_Entities.Count())
		{
			rec = m_Entities.Get(i);
			if (rec)
			{
				rec.m_StepDispM = 0.0;
			}
			i = i + 1;
		}
		if (!ok)
		{
			return;
		}
		if (m_RowsEmitted >= WINDOW_ROWS)
		{
			m_Jobs.EndJob(m_SamplerJobId, "done", "");
			return;
		}
		if (m_SamplerFault == "single_sample" && m_RowsEmitted >= 1)
		{
			m_Jobs.EndJob(m_SamplerJobId, "done", "");
		}
	}

	protected void DoPreflight(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		if (!m_Probe.LeaseOk())
		{
			Fail(res, "lease_expired");
			return;
		}
		string expectedWorld = GetStrArg(args, "expected_world", "");
		string requiredClasses = GetStrArg(args, "required_classes_csv", "");
		string expectedSig = GetStrArg(args, "expected_modset_sig", "");
		string expectedAddons = GetStrArg(args, "expected_addons_csv", "");
		float centerX = GetNumArg(args, "center_x_m", 7500.0);
		float centerZ = GetNumArg(args, "center_z_m", 7500.0);
		float clearR = GetNumArg(args, "clear_radius_m", 65.0);
		float fixWeather = GetNumArg(args, "fix_weather_b", 1.0);
		if (!m_Probe.IsFiniteF(centerX) || !m_Probe.IsFiniteF(centerZ) || !m_Probe.IsFiniteF(clearR) || clearR <= 0.0)
		{
			Reject(res, "bad_args");
			return;
		}
		m_CenterX = centerX;
		m_CenterZ = centerZ;
		m_ClearRadius = clearR;
		ComputeModset();
		string worldName = GetWorldName();
		if (expectedWorld != "" && worldName != expectedWorld)
		{
			Reject(res, "world_mismatch");
			return;
		}
		if (expectedSig != "" && m_ModsetSig != expectedSig)
		{
			Reject(res, "modset_mismatch");
			return;
		}
		if (expectedAddons != "" && m_LoadedAddonsCsv != expectedAddons)
		{
			Reject(res, "modset_mismatch");
			return;
		}
		array<string> req = new array<string>();
		SplitCsv(requiredClasses, req);
		int i = 0;
		while (i < req.Count())
		{
			string cls = req.Get(i);
			if (cls != "")
			{
				if (!g_Game.ConfigIsExisting("CfgVehicles " + cls))
				{
					Reject(res, "missing_class:" + cls);
					return;
				}
				// eAI_*: Expansion; ConfigGetInt(scope) no es fiable ahi.
				// Vanilla: scope<2 (p.ej. ZmbM_CitizenASkinny_Base) no es instanciable.
				if (cls.Length() < 4 || cls.Substring(0, 4) != "eAI_")
				{
					int sc = g_Game.ConfigGetInt("CfgVehicles " + cls + " scope");
					if (sc < 2)
					{
						Reject(res, "missing_class:" + cls);
						return;
					}
				}
			}
			i = i + 1;
		}
		if (!FindDirector())
		{
			Reject(res, "no_director_player");
			return;
		}
		int dynN = 0;
		int forN = 0;
		Object firstForeign = null;
		CountCensus(dynN, forN, firstForeign);
		if (dynN > 0 || forN > 0)
		{
			string why = "area_not_clear";
			if (firstForeign)
			{
				why = why + ":" + firstForeign.GetType();
			}
			Reject(res, why);
			return;
		}
		int orig = 0;
		if (m_Director.GetAllowDamage())
		{
			orig = 1;
		}
		m_Director.SetAllowDamage(false);
		m_DirectorOrigAllowB = orig;
		m_DirectorAllowB = 0;
		m_DirectorValid = true;
		m_CycleId = op.op_id;
		float overcast = 0.0;
		float rain = 0.0;
		float fog = 0.0;
		Weather weather = g_Game.GetWeather();
		if (fixWeather != 0.0)
		{
			World world = g_Game.GetWorld();
			if (world)
			{
				world.SetDate(2026, 6, 15, 12, 0);
			}
			if (weather)
			{
				weather.GetOvercast().Set(0.0, 0.0, 0.0);
				weather.GetRain().Set(0.0, 0.0, 0.0);
				weather.GetFog().Set(0.0, 0.0, 0.0);
				weather.SetWeatherUpdateFreeze(true);
			}
		}
		if (weather)
		{
			overcast = weather.GetOvercast().GetActual();
			rain = weather.GetRain().GetActual();
			fog = weather.GetFog().GetActual();
		}
		array<Man> players = new array<Man>();
		g_Game.GetPlayers(players);
		int playersN = 0;
		if (players)
		{
			playersN = players.Count();
		}
		vector dpos = m_Director.GetPosition();
		int isServerB = 0;
		if (IsServerPeer())
		{
			isServerB = 1;
		}
		res.status = "done";
		EnsurePayloadHas(res.read);
		PutStr(res.read, "world_name", worldName);
		PutStr(res.read, "loaded_addons_csv", m_LoadedAddonsCsv);
		PutStr(res.read, "modset_sig", m_ModsetSig);
		PutNum(res.read, "is_server_b", isServerB);
		PutNum(res.read, "players_n", playersN);
		PutNum(res.read, "cfg_patches_total_n", m_PatchesTotalN);
		PutNum(res.read, "center_y_m", g_Game.SurfaceY(m_CenterX, m_CenterZ));
		PutNum(res.read, "director_x_m", dpos[0]);
		PutNum(res.read, "director_z_m", dpos[2]);
		PutNum(res.read, "director_orig_allow_damage_b", m_DirectorOrigAllowB);
		PutNum(res.read, "director_allow_damage_b", m_DirectorAllowB);
		PutNum(res.read, "overcast", overcast);
		PutNum(res.read, "rain", rain);
		PutNum(res.read, "fog", fog);
		PutNum(res.read, "census_dynamic_n", dynN);
		PutNum(res.read, "census_foreign_n", forN);
		PutNum(res.read, "tick_ms", m_Probe.NowMs());
		PutNum(res.read, "frame", m_Probe.m_Frame);
		PutNum(res.read, "avg_fps_now", g_Game.GetAvgFPS(64));
		m_PreflightDone = true;
		m_CurrentStepId = "";
		m_ForeignInjectedB = false;
	}

	protected void DoStepApply(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string stepId = GetStrArg(args, "step_id", "");
		int dr;
		int dc;
		int sk;
		int pa;
		string cleanupStatus;
		int i;
		float x;
		float z;
		float y;
		Object obj;
		int modI;
		if (stepId == "cleanup")
		{
			dr = 0;
			dc = 0;
			sk = 0;
			pa = 0;
			ClearScene(true, dr, dc, sk, pa);
			m_CurrentStepId = "cleanup";
			m_PreflightDone = false;
			cleanupStatus = "clean";
			if (sk + pa > 0)
			{
				cleanupStatus = "partial_foreign_content";
			}
			int rootsN = CountAliveRoots();
			int childrenN = CountAliveWardrobe();
			res.status = "done";
			EnsurePayloadHas(res.read);
			PutStr(res.read, "step_id", "cleanup");
			PutStr(res.read, "modset_sig", m_ModsetSig);
			PutStr(res.read, "cleanup_status", cleanupStatus);
			PutNum(res.read, "objects_n", 0);
			PutNum(res.read, "infected_n", 0);
			PutNum(res.read, "animals_n", 0);
			PutNum(res.read, "actors_n", 0);
			PutNum(res.read, "wardrobe_per_actor_n", 0);
			PutNum(res.read, "objects_alive_n", CountAliveKind(1));
			PutNum(res.read, "infected_alive_n", CountAliveKind(2));
			PutNum(res.read, "animals_alive_n", CountAliveKind(3));
			PutNum(res.read, "actors_alive_n", CountAliveKind(4));
			PutNum(res.read, "roots_alive_n", rootsN);
			PutNum(res.read, "children_alive_n", childrenN);
			PutNum(res.read, "entities_alive_n", rootsN + childrenN);
			PutNum(res.read, "deleted_prev_roots_n", dr);
			PutNum(res.read, "deleted_prev_children_n", dc);
			PutNum(res.read, "skipped_foreign_containers_n", sk);
			PutNum(res.read, "preserved_ancestors_n", pa);
			PutNum(res.read, "spawn_flags_obj_n", FLAGS_OBJ);
			PutNum(res.read, "spawn_flags_ai_n", FLAGS_AI);
			PutNum(res.read, "director_orig_allow_damage_b", m_DirectorOrigAllowB);
			PutNum(res.read, "director_allow_damage_b", m_DirectorAllowB);
			PutNum(res.read, "apply_cost_ms", 0.0);
			PutNum(res.read, "tick_ms", m_Probe.NowMs());
			PutNum(res.read, "frame", m_Probe.m_Frame);
			return;
		}
		if (stepId != "base" && stepId != "fixture" && stepId != "inc1" && stepId != "inc2")
		{
			Reject(res, "bad_args:step_id");
			return;
		}
		if (!m_Probe.LeaseOk())
		{
			Fail(res, "lease_expired");
			return;
		}
		if (!m_PreflightDone)
		{
			Reject(res, "preflight_not_done");
			return;
		}
		if (m_SamplerActive)
		{
			Reject(res, "busy");
			return;
		}
		float fObj = GetNumArg(args, "objects_n", 0.0);
		float fInf = GetNumArg(args, "infected_n", 0.0);
		float fAni = GetNumArg(args, "animals_n", 0.0);
		float fAct = GetNumArg(args, "actors_n", 0.0);
		float fWard = GetNumArg(args, "wardrobe_per_actor_n", 0.0);
		if (!m_Probe.IsIntF(fObj) || fObj < 0.0)
		{
			Reject(res, "bad_args:objects_n");
			return;
		}
		if (!m_Probe.IsIntF(fInf) || fInf < 0.0)
		{
			Reject(res, "bad_args:infected_n");
			return;
		}
		if (!m_Probe.IsIntF(fAni) || fAni < 0.0)
		{
			Reject(res, "bad_args:animals_n");
			return;
		}
		if (!m_Probe.IsIntF(fAct) || fAct < 0.0)
		{
			Reject(res, "bad_args:actors_n");
			return;
		}
		if (!m_Probe.IsIntF(fWard) || fWard < 0.0)
		{
			Reject(res, "bad_args:wardrobe_per_actor_n");
			return;
		}
		int objN = (int)fObj;
		int infN = (int)fInf;
		int aniN = (int)fAni;
		int actN = (int)fAct;
		int wardN = (int)fWard;
		if (objN > 40 || infN > 20 || aniN > 6 || actN > 4 || wardN > 5)
		{
			Reject(res, "limit_exceeded");
			return;
		}
		int rootsTotal = objN + infN + aniN + actN;
		if (rootsTotal > 70 || rootsTotal + actN * wardN > 90)
		{
			Reject(res, "limit_exceeded");
			return;
		}
		if (actN > 0 && (!g_Game.ConfigIsExisting("CfgVehicles eAI_SurvivorM_Mirek") || !g_Game.ConfigIsExisting("CfgVehicles eAI_SurvivorF_Eva")))
		{
			Reject(res, "expansion_unavailable");
			return;
		}
		float startMs = m_Probe.NowMs();
		dr = 0;
		dc = 0;
		sk = 0;
		pa = 0;
		ClearScene(false, dr, dc, sk, pa);
		m_CurrentStepId = stepId;
		i = 0;
		while (i < objN)
		{
			modI = i % 10;
			x = 7470.0 + modI * 2.5;
			z = 7525.0 + ((i - modI) / 10) * 2.5;
			y = g_Game.SurfaceY(x, z);
			obj = SpawnRoot("SeaChest", x, y, z, FLAGS_OBJ, 1, 0, i);
			if (!obj)
			{
				Reject(res, "spawn_failed:objects:" + i.ToString());
				return;
			}
			i = i + 1;
		}
		i = 0;
		while (i < infN)
		{
			modI = i % 5;
			x = 7520.0 + modI * 4.0;
			z = 7525.0 + ((i - modI) / 5) * 4.0;
			y = g_Game.SurfaceY(x, z);
			obj = SpawnRoot("ZmbM_CitizenASkinny_Blue", x, y, z, FLAGS_AI, 2, 3, i);
			if (!obj)
			{
				Reject(res, "spawn_failed:infected:" + i.ToString());
				return;
			}
			i = i + 1;
		}
		i = 0;
		while (i < aniN)
		{
			modI = i % 5;
			x = 7465.0 + modI * 4.0;
			z = 7460.0 + ((i - modI) / 5) * 4.0;
			y = g_Game.SurfaceY(x, z);
			obj = SpawnRoot("Animal_CapraHircus_Brown", x, y, z, FLAGS_AI, 3, 3, i);
			if (!obj)
			{
				Reject(res, "spawn_failed:animals:" + i.ToString());
				return;
			}
			i = i + 1;
		}
		int a = 0;
		while (a < actN)
		{
			modI = a % 2;
			float ax = 7508.0 + modI * 15.0;
			float az = 7470.0 - ((a - modI) / 2) * 15.0;
			float ay = g_Game.SurfaceY(ax, az);
			string character = "SurvivorM_Mirek";
			int role = 1;
			if (a % 2 == 1)
			{
				character = "SurvivorF_Eva";
				role = 2;
			}
			// Único camino de creación: el mismo registro que usan act_observe/act_behaviour_run/
			// act_emote_run. Antes se creaba aquí un juego y act_scene_apply creaba otro (foreign=actors_n).
			DSBX_QA_X_Actor actorExt = ActorExt();
			if (!actorExt)
			{
				Reject(res, "expansion_unavailable");
				return;
			}
			PlayerBase actorEnt = actorExt.BenchActorCreate("a" + a.ToString(), character, ax, az);
			if (!actorEnt)
			{
				Reject(res, "spawn_failed:actors:" + a.ToString());
				return;
			}
			Object actor = RegisterRoot(actorEnt, ax, ay, az, 4, role, a);
			if (!actor)
			{
				Reject(res, "spawn_failed:actors:" + a.ToString());
				return;
			}
			SpawnWardrobe(actor, a, wardN);
			a = a + 1;
		}
		int aliveObj = CountAliveKind(1);
		int aliveInf = CountAliveKind(2);
		int aliveAni = CountAliveKind(3);
		int aliveAct = CountAliveKind(4);
		int aliveWard = CountAliveWardrobe();
		if (aliveObj != objN)
		{
			Reject(res, "spawn_failed:objects:0");
			return;
		}
		if (aliveInf != infN)
		{
			Reject(res, "spawn_failed:infected:0");
			return;
		}
		if (aliveAni != aniN)
		{
			Reject(res, "spawn_failed:animals:0");
			return;
		}
		if (aliveAct != actN)
		{
			Reject(res, "spawn_failed:actors:0");
			return;
		}
		if (aliveWard != actN * wardN)
		{
			Reject(res, "spawn_failed:wardrobe:0");
			return;
		}
		float costMs = m_Probe.NowMs() - startMs;
		cleanupStatus = "clean";
		if (sk + pa > 0)
		{
			cleanupStatus = "partial_foreign_content";
		}
		int rootsAlive = aliveObj + aliveInf + aliveAni + aliveAct;
		res.status = "done";
		EnsurePayloadHas(res.read);
		PutStr(res.read, "step_id", stepId);
		PutStr(res.read, "modset_sig", m_ModsetSig);
		PutStr(res.read, "cleanup_status", cleanupStatus);
		PutNum(res.read, "objects_n", objN);
		PutNum(res.read, "infected_n", infN);
		PutNum(res.read, "animals_n", aniN);
		PutNum(res.read, "actors_n", actN);
		PutNum(res.read, "wardrobe_per_actor_n", wardN);
		PutNum(res.read, "objects_alive_n", aliveObj);
		PutNum(res.read, "infected_alive_n", aliveInf);
		PutNum(res.read, "animals_alive_n", aliveAni);
		PutNum(res.read, "actors_alive_n", aliveAct);
		PutNum(res.read, "roots_alive_n", rootsAlive);
		PutNum(res.read, "children_alive_n", aliveWard);
		PutNum(res.read, "entities_alive_n", rootsAlive + aliveWard);
		PutNum(res.read, "deleted_prev_roots_n", dr);
		PutNum(res.read, "deleted_prev_children_n", dc);
		PutNum(res.read, "skipped_foreign_containers_n", sk);
		PutNum(res.read, "preserved_ancestors_n", pa);
		PutNum(res.read, "spawn_flags_obj_n", FLAGS_OBJ);
		PutNum(res.read, "spawn_flags_ai_n", FLAGS_AI);
		PutNum(res.read, "director_orig_allow_damage_b", m_DirectorOrigAllowB);
		PutNum(res.read, "director_allow_damage_b", m_DirectorAllowB);
		PutNum(res.read, "apply_cost_ms", costMs);
		PutNum(res.read, "tick_ms", m_Probe.NowMs());
		PutNum(res.read, "frame", m_Probe.m_Frame);
	}

	protected void DoWindowStart(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string stepId = GetStrArg(args, "step_id", "");
		if (stepId != "base" && stepId != "fixture" && stepId != "inc1" && stepId != "inc2")
		{
			Reject(res, "bad_args:step_id");
			return;
		}
		string expectedSig = GetStrArg(args, "expected_modset_sig", "");
		if (expectedSig != "" && expectedSig != m_ModsetSig)
		{
			Reject(res, "modset_mismatch");
			return;
		}
		if (!m_PreflightDone)
		{
			Reject(res, "preflight_not_done");
			return;
		}
		if (m_SamplerActive)
		{
			Reject(res, "busy");
			return;
		}
		float warmup = GetNumArg(args, "warmup_ms", 30000.0);
		float duration = GetNumArg(args, "duration_ms", 60000.0);
		float sample = GetNumArg(args, "sample_step_ms", 1000.0);
		if (warmup < 0.0 || duration <= 0.0 || sample <= 0.0)
		{
			Reject(res, "bad_args");
			return;
		}
		if (!m_Probe.LeaseOk())
		{
			Fail(res, "lease_expired");
			return;
		}
		string err = m_Jobs.StartJob(this, op.op_id, "perf_sampler", m_WindowNcol, m_NoScol, 8, 4096, 900000.0, "stop");
		if (err != "")
		{
			Reject(res, err);
			return;
		}
		DSBX_QA_Job job = m_Jobs.GetJob(op.op_id);
		if (job)
		{
			job.m_ExtHandlesDeadman = true;
		}
		m_SamplerActive = true;
		m_SamplerJobId = op.op_id;
		m_SamplerFault = m_Probe.GetOpFault();
		m_SamplerStepId = stepId;
		m_SamplerSig = m_ModsetSig;
		m_StartTickMs = m_Probe.NowMs();
		m_StartFrame = m_Probe.m_Frame;
		m_WarmupMs = warmup;
		m_DurationMs = duration;
		m_SampleStepMs = sample;
		m_RowsEmitted = 0;
		m_SampleStartedB = false;
		m_NextSampleMs = 0.0;
		m_DtsumMs = 0.0;
		m_PrevFrame = (float)m_StartFrame;
		m_PrevTickMs = m_StartTickMs;
		m_LastRowFrame = (float)m_StartFrame;
		m_LastRowTickMs = m_StartTickMs;
		m_LastRowDtsumMs = 0.0;
		int expectedRows = (int)(duration / sample) + 1;
		if (m_SamplerFault == "single_sample")
		{
			expectedRows = 1;
		}
		res.status = "done";
		// FillStartRead ya inserta 'payload' en has; EnsurePayloadHas va DESPUES y no duplica (el oraculo exige has == [payload]).
		m_Jobs.FillStartRead(res.read, op.op_id, "perf_sampler");
		EnsurePayloadHas(res.read);
		PutStr(res.read, "step_id", stepId);
		PutStr(res.read, "modset_sig", m_ModsetSig);
		PutNum(res.read, "start_tick_ms", m_StartTickMs);
		PutNum(res.read, "start_frame", (float)m_StartFrame);
		PutNum(res.read, "warmup_ms", warmup);
		PutNum(res.read, "duration_ms", duration);
		PutNum(res.read, "sample_step_ms", sample);
		PutNum(res.read, "expected_rows_n", (float)expectedRows);
	}

	protected void InjectForeign()
	{
		ClearN4Foreign();
		if (m_ForeignInjectedB)
		{
			return;
		}
		DSBX_QA_PerfEntity chest = null;
		DSBX_QA_PerfEntity actor = null;
		int i = 0;
		while (i < m_Entities.Count())
		{
			DSBX_QA_PerfEntity rec = m_Entities.Get(i);
			if (rec && IsEntityAlive(rec.m_Ref))
			{
				if (!chest && rec.m_Kind == 1)
				{
					chest = rec;
				}
				if (!actor && rec.m_Kind == 4 && rec.m_Role == 2)
				{
					actor = rec;
				}
				if (!actor && rec.m_Kind == 4)
				{
					actor = rec;
				}
			}
			i = i + 1;
		}
		if (!chest || !actor)
		{
			return;
		}
		m_ForeignChestContainerN = chest.m_SceneIdx;
		m_ForeignGarmentContainerN = actor.m_SceneIdx;
		EntityAI chestEnt = EntityAI.Cast(chest.m_Ref);
		EntityAI actorEnt = EntityAI.Cast(actor.m_Ref);
		if (chestEnt && chestEnt.GetInventory())
		{
			EntityAI chestRag = chestEnt.GetInventory().CreateInInventory("Rag");
			if (chestRag)
			{
				m_ForeignChest = chestRag;
				m_ForeignChestId = NetLow(chestRag);
			}
		}
		if (actorEnt && actorEnt.GetInventory())
		{
			// El contrato N6 pide el segundo Rag dentro de una prenda propia equipada: si se crea
			// en el inventario del actor puede acabar en cargo suelto y entonces cleanup borra
			// todas las prendas (wardrobe_n=0) en vez de preservar la prenda con carga ajena.
			EntityAI garmentRag = null;
			int g = 0;
			while (g < m_Entities.Count())
			{
				DSBX_QA_PerfEntity grec = m_Entities.Get(g);
				if (grec && grec.m_Kind == 5 && grec.m_Owner == actor.m_Ref && IsEntityAlive(grec.m_Ref))
				{
					EntityAI garment = EntityAI.Cast(grec.m_Ref);
					if (garment && garment.GetInventory())
					{
						garmentRag = garment.GetInventory().CreateInInventory("Rag");
						if (garmentRag)
						{
							break;
						}
					}
				}
				g = g + 1;
			}
			if (!garmentRag)
			{
				garmentRag = actorEnt.GetInventory().CreateInInventory("Rag");
			}
			if (garmentRag)
			{
				m_ForeignGarment = garmentRag;
				m_ForeignGarmentId = NetLow(garmentRag);
			}
		}
		m_ForeignInjectedB = (m_ForeignChest != null || m_ForeignGarment != null);
	}

	protected void DoSnap(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string stepId = GetStrArg(args, "step_id", "");
		int pageN = (int)GetNumArg(args, "page_n", 0.0);
		int inject = (int)GetNumArg(args, "inject_foreign_cargo_b", 0.0);
		if (pageN < 0)
		{
			Reject(res, "bad_args");
			return;
		}
		if (inject != 0 && inject != 1)
		{
			Reject(res, "bad_args");
			return;
		}
		// N4: el runner pide snapshots con qa_fault=foreign_present antes y despues del
		// rechazo; el estimulo debe ser el mismo objeto en ambos y desaparecer al snapshot limpio.
		string snapFault = m_Probe.GetOpFault();
		if (snapFault == "foreign_present" || snapFault == "n4_foreign")
		{
			EnsureN4Foreign();
		}
		else
		{
			ClearN4Foreign();
		}
		if (inject == 1)
		{
			InjectForeign();
		}
		PinObjects();
		int total = 0;
		int i = 0;
		DSBX_QA_PerfEntity rec;
		while (i < m_Entities.Count())
		{
			rec = m_Entities.Get(i);
			if (rec && rec.m_Kind >= 1 && rec.m_Kind <= 4 && IsEntityAlive(rec.m_Ref))
			{
				total = total + 1;
			}
			i = i + 1;
		}
		int pagesN;
		int startRow;
		int endRow;
		if (!PageRange(total, SNAP_PAGE_ROWS, pageN, pagesN, startRow, endRow))
		{
			Reject(res, "bad_args");
			return;
		}
		int dynN;
		int forN;
		Object firstForeign = null;
		CountCensus(dynN, forN, firstForeign);
		array<float> ncell = new array<float>();
		array<string> scell = new array<string>();
		int rowIdx = 0;
		i = 0;
		while (i < m_Entities.Count())
		{
			rec = m_Entities.Get(i);
			if (!rec || rec.m_Kind < 1 || rec.m_Kind > 4 || !IsEntityAlive(rec.m_Ref))
			{
				i = i + 1;
				continue;
			}
			if (rowIdx >= startRow && rowIdx < endRow)
			{
				vector p = rec.m_Ref.GetPosition();
				int wardrobe = 0;
				if (rec.m_Kind == 4)
				{
					wardrobe = WardrobeForActor(rec.m_Ref);
				}
				int aiB = 0;
				if (rec.m_Kind >= 2)
				{
					aiB = 1;
				}
				int foreignB = 0;
				if (ForeignDescendantsN(rec.m_Ref) > 0)
				{
					foreignB = 1;
				}
				ncell.Insert(rec.m_SceneIdx);
				ncell.Insert(rec.m_Kind);
				ncell.Insert(rec.m_Role);
				ncell.Insert(1);
				ncell.Insert(wardrobe);
				ncell.Insert(aiB);
				ncell.Insert(p[0]);
				ncell.Insert(p[1]);
				ncell.Insert(p[2]);
				ncell.Insert(rec.m_CumDispM);
				ncell.Insert(rec.m_WpLegs);
				ncell.Insert(rec.m_EmotePlayingB);
				ncell.Insert(rec.m_EmotePendingB);
				ncell.Insert(rec.m_EmoteCbIdN);
				ncell.Insert(rec.m_EmoteCbStateN);
				ncell.Insert(rec.m_EmoteActiveTicksN);
				ncell.Insert(rec.m_EmoteCompletionsN);
				ncell.Insert(foreignB);
			}
			rowIdx = rowIdx + 1;
			i = i + 1;
		}
		res.status = "done";
		EnsurePayloadHas(res.read);
		PutStr(res.read, "step_id", stepId);
		PutStr(res.read, "modset_sig", m_ModsetSig);
		PutNum(res.read, "page_n", (float)pageN);
		PutNum(res.read, "pages_n", (float)pagesN);
		PutNum(res.read, "objects_alive_n", (float)CountAliveKind(1));
		PutNum(res.read, "infected_alive_n", (float)CountAliveKind(2));
		PutNum(res.read, "animals_alive_n", (float)CountAliveKind(3));
		PutNum(res.read, "actors_alive_n", (float)CountAliveKind(4));
		PutNum(res.read, "roots_alive_n", (float)total);
		PutNum(res.read, "children_alive_n", (float)CountAliveWardrobe());
		PutNum(res.read, "entities_alive_n", (float)(total + CountAliveWardrobe()));
		PutNum(res.read, "census_dynamic_n", (float)dynN);
		PutNum(res.read, "census_foreign_n", (float)forN);
		int foreignLo = 0;
		int foreignHi = 0;
		int chestLo = 0;
		int chestHi = 0;
		int garmentLo = 0;
		int garmentHi = 0;
		if (firstForeign)
		{
			firstForeign.GetNetworkID(foreignLo, foreignHi);
		}
		if (m_ForeignChest)
		{
			m_ForeignChest.GetNetworkID(chestLo, chestHi);
		}
		if (m_ForeignGarment)
		{
			m_ForeignGarment.GetNetworkID(garmentLo, garmentHi);
		}
		m_CensusForeignId = foreignLo;
		m_ForeignChestId = chestLo;
		m_ForeignGarmentId = garmentLo;
		PutNum(res.read, "census_foreign_id_n", foreignLo);
		PutNum(res.read, "foreign_chest_id_n", chestLo);
		PutNum(res.read, "foreign_garment_id_n", garmentLo);
		PutNum(res.read, "foreign_chest_container_n", (float)m_ForeignChestContainerN);
		PutNum(res.read, "foreign_garment_container_n", (float)m_ForeignGarmentContainerN);
		PutNum(res.read, "foreign_injected_b", (float)inject);
		PutNum(res.read, "director_orig_allow_damage_b", (float)m_DirectorOrigAllowB);
		PutNum(res.read, "director_allow_damage_b", (float)m_DirectorAllowB);
		PutNum(res.read, "tick_ms", m_Probe.NowMs());
		PutNum(res.read, "frame", (float)m_Probe.m_Frame);
		PutNum(res.read, "avg_fps_now", g_Game.GetAvgFPS(64));
		int c = 0;
		while (c < m_SnapNcol.Count())
		{
			res.read.ncol.Insert(m_SnapNcol.Get(c));
			c = c + 1;
		}
		res.read.ncell = ncell;
		res.read.scol = m_NoScol;
		res.read.scell = scell;
		res.read.rows = endRow - startRow;
	}

	protected void DoSnapClient(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		DoSnap(op, args, res);
	}

	protected void DoBudget(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string expectedSig = GetStrArg(args, "expected_modset_sig", "");
		if (expectedSig != "" && expectedSig != m_ModsetSig)
		{
			Reject(res, "modset_mismatch");
			return;
		}
		int maxObj = (int)GetNumArg(args, "max_objects_n", 0.0);
		int maxInf = (int)GetNumArg(args, "max_infected_n", 0.0);
		int maxAni = (int)GetNumArg(args, "max_animals_n", 0.0);
		int maxAct = (int)GetNumArg(args, "max_actors_n", 0.0);
		int maxWard = (int)GetNumArg(args, "max_wardrobe_per_actor_n", 5.0);
		int maxChildren = (int)GetNumArg(args, "max_children_n", 0.0);
		int maxRoots = (int)GetNumArg(args, "max_combined_roots_n", 0.0);
		int maxEntities = (int)GetNumArg(args, "max_combined_entities_n", 0.0);
		int candObj = (int)GetNumArg(args, "cand_objects_n", 0.0);
		int candInf = (int)GetNumArg(args, "cand_infected_n", 0.0);
		int candAni = (int)GetNumArg(args, "cand_animals_n", 0.0);
		int candAct = (int)GetNumArg(args, "cand_actors_n", 0.0);
		int candWTot = (int)GetNumArg(args, "cand_wardrobe_total_n", 0.0);
		int candWMax = (int)GetNumArg(args, "cand_wardrobe_max_per_actor_n", 0.0);
		int candExtra = (int)GetNumArg(args, "cand_extra_children_n", 0.0);
		int candRoots = candObj + candInf + candAni + candAct;
		int candChildren = candWTot + candExtra;
		int candEntities = candRoots + candChildren;
		string violation = "";
		if (m_Probe.GetOpFault() != "accept_budget_exceeded")
		{
			if (candObj > maxObj)
			{
				violation = "budget_exceeded:objects";
			}
			else if (candInf > maxInf)
			{
				violation = "budget_exceeded:infected";
			}
			else if (candAni > maxAni)
			{
				violation = "budget_exceeded:animals";
			}
			else if (candAct > maxAct)
			{
				violation = "budget_exceeded:actors";
			}
			else if (candWMax > maxWard)
			{
				violation = "budget_exceeded:wardrobe_per_actor";
			}
			else if (candChildren > maxChildren)
			{
				violation = "budget_exceeded:children_total";
			}
			else if (candRoots > maxRoots)
			{
				violation = "budget_exceeded:combined_roots";
			}
			else if (candEntities > maxEntities)
			{
				violation = "budget_exceeded:combined_entities";
			}
		}
		if (violation != "")
		{
			Reject(res, violation);
			return;
		}
		int headRoots = maxRoots - candRoots;
		if (headRoots < 0)
		{
			headRoots = 0;
		}
		int headEntities = maxEntities - candEntities;
		if (headEntities < 0)
		{
			headEntities = 0;
		}
		res.status = "done";
		EnsurePayloadHas(res.read);
		PutStr(res.read, "budget_status", "accepted");
		PutStr(res.read, "violation_path", "");
		PutNum(res.read, "cand_roots_n", (float)candRoots);
		PutNum(res.read, "cand_children_n", (float)candChildren);
		PutNum(res.read, "cand_entities_n", (float)candEntities);
		PutNum(res.read, "headroom_roots_n", (float)headRoots);
		PutNum(res.read, "headroom_entities_n", (float)headEntities);
		PutNum(res.read, "spawned_orders_n", 0.0);
	}

	protected bool PageRange(int total, int pageSize, int pageN, out int pagesN, out int startRow, out int endRow)
	{
		pagesN = 0;
		startRow = 0;
		endRow = 0;
		if (total <= 0)
		{
			pagesN = 1;
			if (pageN != 0)
			{
				return false;
			}
			return true;
		}
		pagesN = (total + pageSize - 1) / pageSize;
		if (pageN < 0 || pageN >= pagesN)
		{
			return false;
		}
		startRow = pageN * pageSize;
		endRow = startRow + pageSize;
		if (endRow > total)
		{
			endRow = total;
		}
		return true;
	}
}
