const int DSBX_QA_RPC_TAKE_GO = 26102850;
const int DSBX_QA_RPC_TAKE_STOP_KEY = 26102851;
const int DSBX_QA_RPC_TAKE_STOP_ACK = 26102852;
const int DSBX_QA_RPC_TAKE_READY = 26102853;
const int DSBX_QA_RPC_TAKE_STOP_NOTIFY = 26102854;
const int DSBX_QA_RPC_TAKE_STATE = 26102855;

class DSBX_QA_TakeActor : Managed
{
	string m_Id;
	string m_Character;
	string m_Class;
	PlayerBase m_Ent;
	vector m_Mark;
	vector m_Dest;
	int m_LastGestureId;
	int m_LastCmdId;
	int m_LastCbInst;
	bool m_Armed;

	void DSBX_QA_TakeActor()
	{
		m_Id = "";
		m_Character = "";
		m_Class = "";
		m_Ent = null;
		m_Mark = Vector(0.0, 0.0, 0.0);
		m_Dest = Vector(0.0, 0.0, 0.0);
		m_LastGestureId = 0;
		m_LastCmdId = 0;
		m_LastCbInst = 0;
		m_Armed = false;
	}
}

class DSBX_QA_TakeCue : Managed
{
	string m_CueId;
	float m_AtMs;
	int m_EmoteId;
	int m_CmdId;
	bool m_Loop;
	bool m_Pending;
	bool m_Future;
	bool m_Fired;

	void DSBX_QA_TakeCue()
	{
		m_CueId = "";
		m_AtMs = 0.0;
		m_EmoteId = 0;
		m_CmdId = 0;
		m_Loop = false;
		m_Pending = false;
		m_Future = false;
		m_Fired = false;
	}
}

class DSBX_QA_TakeTerminal : Managed
{
	string m_TakeId;
	string m_State;
	string m_Origin;
	float m_TermFrame;
	float m_TermTickMs;
	float m_TermDtsumMs;
	float m_TermLeaseAgeMs;
	float m_RestoreFrame;
	float m_CleanupEndFrame;
	float m_CleanupEndTickMs;
	float m_AllowDmgPostB;
	bool m_Restored;
	bool m_CleanupDone;

	void DSBX_QA_TakeTerminal()
	{
		m_TakeId = "";
		m_State = "";
		m_Origin = "";
		m_TermFrame = 0.0;
		m_TermTickMs = 0.0;
		m_TermDtsumMs = 0.0;
		m_TermLeaseAgeMs = 0.0;
		m_RestoreFrame = 0.0;
		m_CleanupEndFrame = 0.0;
		m_CleanupEndTickMs = 0.0;
		m_AllowDmgPostB = 0.0;
		m_Restored = false;
		m_CleanupDone = false;
	}
}

class DSBX_QA_TakeAck : Managed
{
	int m_Epoch;
	string m_TakeId;
	string m_State;
	string m_Origin;
	string m_RespClass;
	float m_ReqTickMs;

	void DSBX_QA_TakeAck()
	{
		m_Epoch = 0;
		m_TakeId = "";
		m_State = "";
		m_Origin = "";
		m_RespClass = "";
		m_ReqTickMs = 0.0;
	}
}

class DSBX_QA_TakeGo : Managed
{
	int m_Epoch;
	string m_TakeId;
	string m_PathHash;
	int m_DispatchFrame;
	float m_SrvSendTickMs;
	float m_SchedCliTickMs;
	int m_RecvFrame;
	float m_RecvTickMs;
	float m_DeliverTickMs;
	bool m_Delivered;
	bool m_Held;

	void DSBX_QA_TakeGo()
	{
		m_Epoch = 0;
		m_TakeId = "";
		m_PathHash = "";
		m_DispatchFrame = 0;
		m_SrvSendTickMs = 0.0;
		m_SchedCliTickMs = 0.0;
		m_RecvFrame = 0;
		m_RecvTickMs = 0.0;
		m_DeliverTickMs = 0.0;
		m_Delivered = false;
		m_Held = false;
	}
}

class DSBX_QA_X_Take : DSBX_QA_Ext
{
	const int TAKE_PAGE_SIZE = 4;
	const int TAKE_MAX_ROWS = 4096;
	const float TAKE_MAX_MS = 900000.0;
	const float TAKE_RETRY_MS = 250.0;
	const float TAKE_PATH_MS = 4500.0;
	const string TAKE_ACTION = "UADsbxQaTakeStop";
	const string TAKE_RESOURCE_ARM = "take";
	const string TAKE_RESOURCE_SRV = "take_srv_watch";
	const string TAKE_RESOURCE_CLI = "take_cli_watch";

	int m_Epoch;
	bool m_SceneApplied;
	string m_TakeId;
	string m_ActiveTakeId;
	string m_ActiveState;
	string m_ActiveOrigin;
	bool m_TakeArmed;
	bool m_TerminalRegistered;
	PlayerBase m_Director;
	string m_DirectorId;
	string m_DirectorEngineUid;
	string m_RegEngineUid;
	float m_AllowDmgPreB;
	float m_AllowDmgPostB;
	float m_AllowDmgSaved;
	float m_ActorCapableB;
	float m_DirectorPresentB;
	float m_SpawnInfectedB;
	float m_SceneOkB;
	float m_ObserverOkB;
	float m_ActorsCountN;
	float m_ExtraEntitiesN;
	float m_TransitionsN;
	float m_RestorationsN;
	float m_AckSentN;
	float m_SrvKeyRecvN;
	float m_SrvKeyRejectedN;
	float m_PendingCuesN;
	float m_ExpEmoteReqIdN;
	float m_FutureCuesFiredN;
	ref array<ref DSBX_QA_TakeActor> m_Actors;
	ref array<ref DSBX_QA_TakeCue> m_Cues;
	ref map<string, ref DSBX_QA_TakeTerminal> m_Terminals;
	ref map<string, string> m_TerminalCache;
	ref map<string, string> m_ClientReady;
	ref array<ref DSBX_QA_TakeAck> m_HeldAcks;
	ref array<ref DSBX_QA_TakeGo> m_GoQueue;
	ZombieBase m_Zombie;
	PlayerIdentity m_ClientIdentity;
	string m_ArmJobId;
	string m_ArmMode;
	string m_StopInject;
	string m_PathHashReq;
	float m_ArmDelayMs;
	float m_SchedSrvTickMs;
	float m_SchedCliTickMs;
	float m_PostStopWatchMs;
	float m_ArmStartMs;
	float m_EffectiveStartMs;
	float m_EffectiveStartDtsum;
	bool m_GoSent;
	bool m_DispatchDone1;
	bool m_DispatchDone2;
	float m_DispatchFrame1;
	float m_DispatchFrame2;
	float m_GoSendFrame;
	float m_GoSendTickMs;
	float m_StopObsFrame;
	float m_TerminalAtMs;
	float m_PostStopEndTickMs;
	string m_SrvWatchJobId;
	float m_SrvWatchMs;
	string m_CliWatchJobId;
	float m_CliWatchMs;
	float m_KeyDelayMs;
	bool m_RetryHoldB;
	Camera m_CliCam;
	bool m_CamReady;
	bool m_CamActive;
	bool m_HudHidden;
	string m_LoadedPathHash;
	string m_PathSpec;
	float m_GoDelayMs;
	bool m_HoldNextGo;
	bool m_HoldGoB;
	int m_CliCachedEpoch;
	string m_CliCachedTakeId;
	string m_CliCachedState;
	string m_CliCachedOrigin;
	string m_CliCachedDirectorId;
	int m_PendingEpoch;
	string m_PendingTakeId;
	string m_PendingSenderId;
	int m_PendingRetrySeq;
	float m_PendingStartMs;
	bool m_PendingOpen;
	float m_LateGoIgnoredN;
	float m_StaleMsgIgnoredN;
	string m_SpoofSenderId;
	string m_LastSenderEngineUid;
	string m_LastPayloadSenderId;
	string m_UiBlocker;
	float m_SafetyExitFrame;
	float m_SafetyLeaseAgeMs;
	float m_KeyActCountN;
	float m_KeyPressStartMs;
	bool m_KeyWasDown;
	float m_CliStateSeq;
	float m_CliStateRecvTickMs;
	float m_NextStateMs;
	float m_LastDirectorHealth;
	float m_GoDeliverStartMs;
	float m_GoSchedCliMs;
	bool m_CamPending;
	ref array<vector> m_PathPos;
	ref array<vector> m_PathYpr;
	ref array<float> m_PathFov;
	ref array<float> m_PathT;
	ref array<string> m_ArmNcol;
	ref array<string> m_ArmScol;
	ref array<string> m_SrvNcol;
	ref array<string> m_SrvScol;
	ref array<string> m_CliNcol;
	ref array<string> m_CliScol;

	void DSBX_QA_X_Take()
	{
		m_Epoch = 0;
		m_SceneApplied = false;
		m_TakeId = "";
		m_ActiveTakeId = "";
		m_ActiveState = "vacia";
		m_ActiveOrigin = "";
		m_TakeArmed = false;
		m_TerminalRegistered = false;
		m_Director = null;
		m_DirectorId = "";
		m_DirectorEngineUid = "";
		m_RegEngineUid = "";
		m_AllowDmgPreB = 0.0;
		m_AllowDmgPostB = 0.0;
		m_AllowDmgSaved = 1.0;
		m_ActorCapableB = 0.0;
		m_DirectorPresentB = 0.0;
		m_SpawnInfectedB = 0.0;
		m_SceneOkB = 0.0;
		m_ObserverOkB = 0.0;
		m_ActorsCountN = 0.0;
		m_ExtraEntitiesN = 0.0;
		m_TransitionsN = 0.0;
		m_RestorationsN = 0.0;
		m_AckSentN = 0.0;
		m_SrvKeyRecvN = 0.0;
		m_SrvKeyRejectedN = 0.0;
		m_PendingCuesN = 0.0;
		m_ExpEmoteReqIdN = 0.0;
		m_FutureCuesFiredN = 0.0;
		m_Actors = new array<ref DSBX_QA_TakeActor>();
		m_Cues = new array<ref DSBX_QA_TakeCue>();
		m_Terminals = new map<string, ref DSBX_QA_TakeTerminal>();
		m_TerminalCache = new map<string, string>();
		m_ClientReady = new map<string, string>();
		m_HeldAcks = new array<ref DSBX_QA_TakeAck>();
		m_GoQueue = new array<ref DSBX_QA_TakeGo>();
		m_Zombie = null;
		m_ClientIdentity = null;
		m_ArmJobId = "";
		m_ArmMode = "";
		m_StopInject = "none";
		m_PathHashReq = "";
		m_ArmDelayMs = 200.0;
		m_SchedSrvTickMs = 0.0;
		m_SchedCliTickMs = 0.0;
		m_PostStopWatchMs = 1500.0;
		m_ArmStartMs = 0.0;
		m_EffectiveStartMs = 0.0;
		m_EffectiveStartDtsum = 0.0;
		m_GoSent = false;
		m_DispatchDone1 = false;
		m_DispatchDone2 = false;
		m_DispatchFrame1 = 0.0;
		m_DispatchFrame2 = 0.0;
		m_GoSendFrame = 0.0;
		m_GoSendTickMs = 0.0;
		m_StopObsFrame = 0.0;
		m_TerminalAtMs = 0.0;
		m_PostStopEndTickMs = 0.0;
		m_SrvWatchJobId = "";
		m_SrvWatchMs = 0.0;
		m_CliWatchJobId = "";
		m_CliWatchMs = 0.0;
		m_KeyDelayMs = 0.0;
		m_RetryHoldB = false;
		m_CliCam = null;
		m_CamReady = false;
		m_CamActive = false;
		m_HudHidden = false;
		m_LoadedPathHash = "";
		m_PathSpec = "";
		m_GoDelayMs = 0.0;
		m_HoldNextGo = false;
		m_HoldGoB = false;
		m_CliCachedEpoch = 0;
		m_CliCachedTakeId = "";
		m_CliCachedState = "";
		m_CliCachedOrigin = "";
		m_CliCachedDirectorId = "";
		m_PendingEpoch = 0;
		m_PendingTakeId = "";
		m_PendingSenderId = "";
		m_PendingRetrySeq = 0;
		m_PendingStartMs = 0.0;
		m_PendingOpen = false;
		m_LateGoIgnoredN = 0.0;
		m_StaleMsgIgnoredN = 0.0;
		m_SpoofSenderId = "";
		m_LastSenderEngineUid = "";
		m_LastPayloadSenderId = "";
		m_UiBlocker = "none";
		m_SafetyExitFrame = 0.0;
		m_SafetyLeaseAgeMs = 0.0;
		m_KeyActCountN = 0.0;
		m_KeyPressStartMs = 0.0;
		m_KeyWasDown = false;
		m_CliStateSeq = 0.0;
		m_CliStateRecvTickMs = 0.0;
		m_NextStateMs = 0.0;
		m_LastDirectorHealth = 1.0;
		m_GoDeliverStartMs = 0.0;
		m_GoSchedCliMs = 0.0;
		m_CamPending = false;
		m_PathPos = new array<vector>();
		m_PathYpr = new array<vector>();
		m_PathFov = new array<float>();
		m_PathT = new array<float>();
		m_ArmNcol = new array<string>();
		m_ArmScol = new array<string>();
		m_SrvNcol = new array<string>();
		m_SrvScol = new array<string>();
		m_CliNcol = new array<string>();
		m_CliScol = new array<string>();
		BuildCols();
		BuildPath();
	}

	void BuildCols()
	{
		m_ArmNcol.Insert("srv_frame");
		m_ArmNcol.Insert("srv_tick_ms");
		m_ArmNcol.Insert("dtsum_ms");
		m_ArmNcol.Insert("take_dtsum_ms");
		m_ArmNcol.Insert("v1");
		m_ArmNcol.Insert("v2");
		m_ArmNcol.Insert("v3");
		m_ArmNcol.Insert("v4");
		m_ArmNcol.Insert("v5");
		m_ArmNcol.Insert("v6");
		m_ArmNcol.Insert("v7");
		m_ArmNcol.Insert("v8");
		m_ArmNcol.Insert("v9");
		m_ArmNcol.Insert("v10");
		m_ArmNcol.Insert("v11");
		m_ArmScol.Insert("row_kind");
		m_ArmScol.Insert("subject_id");
		m_ArmScol.Insert("state_or_origin");
		int i = 0;
		while (i < m_ArmNcol.Count())
		{
			m_SrvNcol.Insert(m_ArmNcol.Get(i));
			i = i + 1;
		}
		i = 0;
		while (i < m_ArmScol.Count())
		{
			m_SrvScol.Insert(m_ArmScol.Get(i));
			i = i + 1;
		}
		m_CliNcol.Insert("cli_frame");
		m_CliNcol.Insert("cli_tick_ms");
		m_CliNcol.Insert("dtsum_ms");
		m_CliNcol.Insert("take_dtsum_ms");
		m_CliNcol.Insert("sandbox_cam_active_b");
		m_CliNcol.Insert("hud_hidden_b");
		m_CliNcol.Insert("quickbar_hide_flag_b");
		m_CliNcol.Insert("quickbar_widget_visible_b");
		m_CliNcol.Insert("cam_x_m");
		m_CliNcol.Insert("cam_y_m");
		m_CliNcol.Insert("cam_z_m");
		m_CliNcol.Insert("cam_yaw_deg");
		m_CliNcol.Insert("cam_pitch_deg");
		m_CliNcol.Insert("cam_fov_deg");
		m_CliNcol.Insert("ack_req_epoch_n");
		m_CliNcol.Insert("ack_cur_epoch_n");
		m_CliNcol.Insert("aux_n");
		m_CliScol.Insert("row_kind");
		m_CliScol.Insert("detail");
		m_CliScol.Insert("ack_req_take_id");
		m_CliScol.Insert("ack_req_state");
		m_CliScol.Insert("ack_req_origin");
		m_CliScol.Insert("ack_resp_class");
		m_CliScol.Insert("ack_cur_take_id");
		m_CliScol.Insert("ack_cur_state");
		m_CliScol.Insert("ack_cur_origin");
	}

	void BuildPath()
	{
		m_PathT.Insert(0.0);
		m_PathT.Insert(1000.0);
		m_PathT.Insert(2000.0);
		m_PathT.Insert(3000.0);
		m_PathT.Insert(4500.0);
		m_PathPos.Insert(Vector(96.0, 11.8, 96.0));
		m_PathPos.Insert(Vector(98.0, 11.9, 97.5));
		m_PathPos.Insert(Vector(100.0, 12.0, 99.0));
		m_PathPos.Insert(Vector(102.0, 12.1, 100.5));
		m_PathPos.Insert(Vector(105.0, 12.2, 102.5));
		m_PathYpr.Insert(Vector(35.0, -8.0, 0.0));
		m_PathYpr.Insert(Vector(38.0, -7.5, 0.0));
		m_PathYpr.Insert(Vector(41.0, -7.0, 0.0));
		m_PathYpr.Insert(Vector(44.0, -6.5, 0.0));
		m_PathYpr.Insert(Vector(48.0, -6.0, 0.0));
		m_PathFov.Insert(60.0);
		m_PathFov.Insert(58.0);
		m_PathFov.Insert(56.0);
		m_PathFov.Insert(54.0);
		m_PathFov.Insert(52.0);
	}

	override bool Handles(string verb, string role)
	{
		if (role == "server")
		{
			if (verb == "take_scene_prep" || verb == "take_srv_observe_start" || verb == "take_arm")
			{
				return true;
			}
			if (verb == "take_clock_ping" || verb == "take_stop")
			{
				return true;
			}
			return false;
		}
		if (role == "client")
		{
			if (verb == "take_cam_prep" || verb == "take_cli_watch_start" || verb == "take_key_op")
			{
				return true;
			}
			if (verb == "take_clock_ping" || verb == "take_stop")
			{
				return true;
			}
			return false;
		}
		return false;
	}

	override void OnStartOp(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string verb = op.verb;
		if (verb == "take_clock_ping")
		{
			DoClockPing(op, args, res);
			return;
		}
		if (verb == "take_key_op")
		{
			DoKeyOp(op, args, res);
			return;
		}
		if (verb == "take_scene_prep")
		{
			DoScenePrep(op, args, res);
			return;
		}
		if (verb == "take_cam_prep")
		{
			DoCamPrep(op, args, res);
			return;
		}
		if (verb == "take_arm")
		{
			DoArm(op, args, res);
			return;
		}
		if (verb == "take_cli_watch_start")
		{
			DoCliWatch(op, args, res);
			return;
		}
		if (verb == "take_srv_observe_start")
		{
			DoSrvWatch(op, args, res);
			return;
		}
		if (verb == "take_stop")
		{
			DoStop(op, args, res);
			return;
		}
		Reject(res, "unknown_verb");
	}
	override void OnTick(float timeslice) {}
	override void OnJobEnd(string job_id, string state, string reason) {}
	override void OnRpc(PlayerIdentity sender, Object target, int rpc_type, ParamsReadContext ctx) {}
	override void OnShutdown() {}
	bool GetStr(DSBX_QA_Args args, string key, out string value)
	{
		value = "";
		int i = 0;
		while (i < args.sk.Count())
		{
			if (args.sk.Get(i) == key)
			{
				value = args.sv.Get(i);
				return true;
			}
			i = i + 1;
		}
		return false;
	}

	bool GetNum(DSBX_QA_Args args, string key, out float value)
	{
		value = 0.0;
		int i = 0;
		while (i < args.nk.Count())
		{
			if (args.nk.Get(i) == key)
			{
				value = args.nv.Get(i);
				return true;
			}
			i = i + 1;
		}
		return false;
	}

	void Reject(DSBX_QA_Result res, string reason)
	{
		res.status = "rejected";
		res.reason = reason;
	}

	void Fail(DSBX_QA_Result res, string reason)
	{
		res.status = "error";
		res.reason = reason;
	}

	float NowMs()
	{
		return m_Probe.NowMs();
	}

	float BoolF(bool b)
	{
		if (b)
		{
			return 1.0;
		}
		return 0.0;
	}

	void AddNum(DSBX_QA_Read read, string name, float value)
	{
		read.nk.Insert(name);
		read.nv.Insert(value);
	}

	void AddStr(DSBX_QA_Read read, string name, string value)
	{
		read.sk.Insert(name);
		read.sv.Insert(value);
	}

	string Trunc(string s)
	{
		if (s.Length() > 1000)
		{
			return s.Substring(0, 1000);
		}
		return s;
	}

	int ColIndex(array<string> cols, string name)
	{
		int i = 0;
		while (i < cols.Count())
		{
			if (cols.Get(i) == name)
			{
				return i;
			}
			i = i + 1;
		}
		return -1;
	}

	DSBX_QA_TakeActor FindActor(string actorId)
	{
		int i = 0;
		while (i < m_Actors.Count())
		{
			DSBX_QA_TakeActor rec = m_Actors.Get(i);
			if (rec && rec.m_Id == actorId && rec.m_Ent)
			{
				return rec;
			}
			i = i + 1;
		}
		return null;
	}

	DSBX_QA_TakeActor FindActorByEnt(PlayerBase ent)
	{
		int i = 0;
		while (i < m_Actors.Count())
		{
			DSBX_QA_TakeActor rec = m_Actors.Get(i);
			if (rec && rec.m_Ent == ent)
			{
				return rec;
			}
			i = i + 1;
		}
		return null;
	}

	float AbsF(float v)
	{
		if (v < 0.0)
		{
			return -v;
		}
		return v;
	}

	float Dist2(vector a, vector b)
	{
		float dx = a[0] - b[0];
		float dz = a[2] - b[2];
		return Math.Sqrt(dx * dx + dz * dz);
	}

	float AngleDiff(float a, float b)
	{
		float d = a - b;
		while (d > 180.0)
		{
			d = d - 360.0;
		}
		while (d < -180.0)
		{
			d = d + 360.0;
		}
		return AbsF(d);
	}

	string PairKey(int epoch, string takeId)
	{
		return epoch.ToString() + ":" + takeId;
	}

	float DtsumMs()
	{
		return m_Probe.m_DtSumMs;
	}

	int FrameN()
	{
		return m_Probe.m_Frame;
	}

	bool LeaseOk()
	{
		return m_Probe.LeaseOk();
	}

	void RowArm(string jobId, string rowKind, string subjectId, string stateOrOrigin, float v1, float v2, float v3, float v4, float v5, float v6, float v7, float v8, float v9, float v10, float v11)
	{
		array<float> n = new array<float>();
		array<string> s = new array<string>();
		n.Insert(FrameN());
		n.Insert(NowMs());
		n.Insert(DtsumMs());
		n.Insert(0.0);
		n.Insert(v1);
		n.Insert(v2);
		n.Insert(v3);
		n.Insert(v4);
		n.Insert(v5);
		n.Insert(v6);
		n.Insert(v7);
		n.Insert(v8);
		n.Insert(v9);
		n.Insert(v10);
		n.Insert(v11);
		s.Insert(rowKind);
		s.Insert(subjectId);
		s.Insert(stateOrOrigin);
		m_Jobs.AppendRow(jobId, n, s);
	}

	// DayZDiag 1.30.164.423 limita los metodos a 16 argumentos ("Maximum arguments count 16 exceeded"): las 7 columnas
	// de texto del ack (ReqTakeId, ReqState, ReqOrigin, RespClass, CurTakeId, CurState, CurOrigin) van en un array;
	// null o elementos que falten se escriben como "" (mismas columnas y mismo orden que antes).
	void RowCli(string jobId, string rowKind, string detail, float camB, float hudB, float quickFlagB, float quickVisB, float ackReqEpoch, float ackCurEpoch, float auxN, array<string> ackS)
	{
		array<float> n = new array<float>();
		array<string> s = new array<string>();
		vector cp = Vector(0.0, 0.0, 0.0);
		float yawDeg = 0.0;
		float pitchDeg = 0.0;
		if (m_CliCam)
		{
			cp = m_CliCam.GetPosition();
			vector cypr = m_CliCam.GetOrientation();
			yawDeg = cypr[0];
			pitchDeg = cypr[1];
		}
		else
		{
			cp = g_Game.GetCurrentCameraPosition();
			vector cdir = g_Game.GetCurrentCameraDirection();
			yawDeg = Math.Atan2(cdir[0], cdir[2]) * Math.RAD2DEG;
			pitchDeg = Math.Asin(cdir[1]) * Math.RAD2DEG;
		}
		n.Insert(FrameN());
		n.Insert(NowMs());
		n.Insert(DtsumMs());
		n.Insert(0.0);
		n.Insert(camB);
		n.Insert(hudB);
		n.Insert(quickFlagB);
		n.Insert(quickVisB);
		n.Insert(cp[0]);
		n.Insert(cp[1]);
		n.Insert(cp[2]);
		n.Insert(yawDeg);
		n.Insert(pitchDeg);
		n.Insert(60.0);
		n.Insert(ackReqEpoch);
		n.Insert(ackCurEpoch);
		n.Insert(auxN);
		s.Insert(rowKind);
		s.Insert(detail);
		for (int ai = 0; ai < 7; ai++)
		{
			if (ackS && ai < ackS.Count())
				s.Insert(ackS[ai]);
			else
				s.Insert("");
		}
		m_Jobs.AppendRow(jobId, n, s);
	}
	PlayerBase FindPlayerNear(vector pos, float radius)
	{
		PlayerBase nearPlayer = PlayerBase.Cast(g_Game.GetPlayer());
		if (nearPlayer && nearPlayer.IsAlive())
		{
			return nearPlayer;
		}
		array<Object> objs = new array<Object>();
		array<CargoBase> proxies = new array<CargoBase>();
		g_Game.GetObjectsAtPosition(pos, radius, objs, proxies);
		int i = 0;
		while (i < objs.Count())
		{
			PlayerBase pb = PlayerBase.Cast(objs.Get(i));
			if (pb && pb.IsAlive())
			{
				return pb;
			}
			i = i + 1;
		}
		return null;
	}

	PlayerBase SpawnActor(string actorClass, vector pos, vector ypr)
	{
		PlayerBase ent = DSBX_QA_ActorRegistry.Get().CreateActor(actorClass, pos);
		if (!ent)
		{
			Object obj = g_Game.CreateObjectEx(actorClass, pos, ECE_PLACE_ON_SURFACE | ECE_INITAI | ECE_NOLIFETIME | ECE_NOPERSISTENCY_WORLD);
			ent = PlayerBase.Cast(obj);
		}
		if (ent)
		{
			ent.SetPosition(pos);
			ent.SetOrientation(ypr);
		}
		return ent;
	}

	bool DressItem(PlayerBase ent, string slotName, string itemClass)
	{
		int slotId = InventorySlots.GetSlotIdFromString(slotName);
		if (slotId < 0)
		{
			return false;
		}
		GameInventory inv = ent.GetInventory();
		if (!inv.HasAttachmentSlot(slotId))
		{
			return false;
		}
		EntityAI made = inv.CreateAttachmentEx(itemClass, slotId);
		if (!made)
		{
			return false;
		}
		return made.IsKindOf(itemClass);
	}

	void SpawnScene()
	{
		ReleaseScene();
		m_Director = FindPlayerNear(Vector(100.0, 10.0, 98.0), 40.0);
		m_DirectorPresentB = BoolF(m_Director != null);
		if (m_Director)
		{
			m_AllowDmgSaved = BoolF(m_Director.GetAllowDamage());
			m_Director.SetPosition(Vector(100.0, 10.0, 98.0));
			m_Director.SetOrientation(Vector(180.0, 0.0, 0.0));
			if (m_Director.GetMeleeFightLogic())
			{
				m_Director.GetMeleeFightLogic().SetBlock(false);
			}
			m_Director.SetAllowDamage(m_AllowDmgPreB != 0.0);
			m_AllowDmgPostB = BoolF(m_Director.GetAllowDamage());
			PlayerIdentity did = m_Director.GetIdentity();
			if (did)
			{
				m_DirectorEngineUid = did.GetId();
				m_RegEngineUid = m_DirectorEngineUid;
			}
		}
		DSBX_QA_TakeActor a1 = new DSBX_QA_TakeActor();
		a1.m_Id = "actor_1";
		a1.m_Character = "SurvivorM_Mirek";
		a1.m_Class = "SurvivorM_Mirek";
		a1.m_Mark = Vector(102.0, 10.0, 104.0);
		a1.m_Dest = Vector(108.0, 10.0, 104.0);
		a1.m_Ent = SpawnActor(a1.m_Class, a1.m_Mark, Vector(90.0, 0.0, 0.0));
		if (a1.m_Ent)
		{
			DressItem(a1.m_Ent, "Body", "TShirt_Blue");
			DressItem(a1.m_Ent, "Legs", "Jeans_Blue");
			DSBX_QA_ActorRegistry.Get().SetBehaviour(a1.m_Ent, "ONCE");
			DSBX_QA_ActorRegistry.Get().AddWaypoint(a1.m_Ent, a1.m_Dest);
			m_Actors.Insert(a1);
		}
		DSBX_QA_TakeActor a2 = new DSBX_QA_TakeActor();
		a2.m_Id = "actor_2";
		a2.m_Character = "SurvivorF_Eva";
		a2.m_Class = "SurvivorF_Eva";
		a2.m_Mark = Vector(104.0, 10.0, 104.0);
		a2.m_Dest = a2.m_Mark;
		a2.m_Ent = SpawnActor(a2.m_Class, a2.m_Mark, Vector(180.0, 0.0, 0.0));
		if (a2.m_Ent)
		{
			DressItem(a2.m_Ent, "Body", "TShirt_Beige");
			DressItem(a2.m_Ent, "Legs", "Jeans_Black");
			m_Actors.Insert(a2);
		}
		m_ActorsCountN = m_Actors.Count();
		Object inf = g_Game.CreateObjectEx("ZmbM_CitizenASkinny_Base", Vector(100.0, 10.0, 99.1), ECE_PLACE_ON_SURFACE | ECE_INITAI | ECE_NOLIFETIME | ECE_NOPERSISTENCY_WORLD);
		m_Zombie = ZombieBase.Cast(inf);
		m_SpawnInfectedB = BoolF(m_Zombie != null);
		m_ExtraEntitiesN = BoolF(m_Zombie != null);
		m_SceneApplied = true;
		m_ActorCapableB = BoolF(m_Actors.Count() >= 2 && m_Director != null);
		m_SceneOkB = BoolF(m_SceneApplied && m_DirectorPresentB != 0.0 && m_ActorsCountN >= 2.0);
		ApplyCues();
	}

	void ReleaseScene()
	{
		DSBX_QA_ActorBackend backend = DSBX_QA_ActorRegistry.Get();
		int i = 0;
		while (i < m_Actors.Count())
		{
			DSBX_QA_TakeActor rec = m_Actors.Get(i);
			if (rec && rec.m_Ent)
			{
				backend.ReleaseActor(rec.m_Ent);
				g_Game.ObjectDelete(rec.m_Ent);
			}
			i = i + 1;
		}
		m_Actors.Clear();
		if (m_Zombie)
		{
			g_Game.ObjectDelete(m_Zombie);
			m_Zombie = null;
		}
		if (m_Director)
		{
			m_Director.SetAllowDamage(m_AllowDmgSaved != 0.0);
		}
		m_Cues.Clear();
		m_PendingCuesN = 0.0;
		m_ExpEmoteReqIdN = 0.0;
		m_FutureCuesFiredN = 0.0;
		m_SceneApplied = false;
		m_SceneOkB = 0.0;
		m_ActorCapableB = 0.0;
		m_ActorsCountN = 0.0;
	}

	void ApplyCues()
	{
		m_Cues.Clear();
		DSBX_QA_TakeCue c1 = new DSBX_QA_TakeCue();
		c1.m_CueId = "cue_1";
		c1.m_AtMs = 0.0;
		c1.m_EmoteId = 13;
		c1.m_CmdId = 1051;
		c1.m_Loop = true;
		m_Cues.Insert(c1);
		DSBX_QA_TakeCue c2 = new DSBX_QA_TakeCue();
		c2.m_CueId = "cue_2";
		c2.m_AtMs = 2600.0;
		c2.m_EmoteId = 1;
		c2.m_CmdId = 1000;
		c2.m_Pending = true;
		m_Cues.Insert(c2);
		DSBX_QA_TakeCue c3 = new DSBX_QA_TakeCue();
		c3.m_CueId = "cue_3";
		c3.m_AtMs = 4300.0;
		c3.m_EmoteId = 44;
		c3.m_CmdId = 1050;
		c3.m_Future = true;
		m_Cues.Insert(c3);
		m_PendingCuesN = 3.0;
	}

	void TickCues(float now)
	{
		if (!m_TakeArmed || !LeaseOk())
		{
			return;
		}
		DSBX_QA_TakeActor a2 = FindActor("actor_2");
		if (!a2 || !a2.m_Ent)
		{
			return;
		}
		EmoteManager em = a2.m_Ent.GetEmoteManager();
		float elapsed = now - m_EffectiveStartMs;
		int i = 0;
		while (i < m_Cues.Count())
		{
			DSBX_QA_TakeCue cue = m_Cues.Get(i);
			if (cue && !cue.m_Fired && elapsed >= cue.m_AtMs)
			{
				cue.m_Fired = true;
				if (cue.m_Pending)
				{
					DSBX_QA_ActorRegistry.Get().SetEmote(a2.m_Ent, cue.m_EmoteId);
					m_ExpEmoteReqIdN = cue.m_EmoteId;
				}
				else if (em)
				{
					em.PlayEmote(cue.m_EmoteId);
					a2.m_LastGestureId = cue.m_EmoteId;
					a2.m_LastCmdId = cue.m_CmdId;
					if (cue.m_Future)
					{
						m_FutureCuesFiredN = m_FutureCuesFiredN + 1.0;
					}
				}
			}
			i = i + 1;
		}
		int pendingN = 0;
		i = 0;
		while (i < m_Cues.Count())
		{
			DSBX_QA_TakeCue cue2 = m_Cues.Get(i);
			if (cue2 && !cue2.m_Fired)
			{
				pendingN = pendingN + 1;
			}
			i = i + 1;
		}
		m_PendingCuesN = pendingN;
	}
	void TickArm(float now) {}
	void TickSrvWatch(float now) {}
	void TickCliWatch(float now) {}
	void TransitionTerminal(string takeId, string state, string origin)
	{
		if (takeId == "")
		{
			return;
		}
		string key = PairKey(m_Epoch, takeId);
		if (m_Terminals.Contains(key))
		{
			DSBX_QA_TakeTerminal old = m_Terminals.Get(key);
			if (old && old.m_State != "" && old.m_State != "rodando" && old.m_State != "armada")
			{
				return;
			}
		}
		DSBX_QA_TakeTerminal term = new DSBX_QA_TakeTerminal();
		term.m_TakeId = takeId;
		term.m_State = state;
		term.m_Origin = origin;
		term.m_TermFrame = FrameN();
		term.m_TermTickMs = NowMs();
		term.m_TermDtsumMs = DtsumMs();
		term.m_TermLeaseAgeMs = m_Probe.LeaseAgeMs();
		m_Terminals.Set(key, term);
		m_ActiveTakeId = takeId;
		m_ActiveState = state;
		m_ActiveOrigin = origin;
		m_TakeArmed = false;
		m_TerminalRegistered = true;
		m_TerminalAtMs = NowMs();
		m_TransitionsN = m_TransitionsN + 1.0;
		DSBX_QA_TakeActor a2 = FindActor("actor_2");
		if (a2 && a2.m_Ent)
		{
			DSBX_QA_ActorRegistry.Get().SetEmote(a2.m_Ent, 0);
			EmoteManager em = a2.m_Ent.GetEmoteManager();
			if (em && em.m_Callback)
			{
				em.m_Callback.Cancel();
			}
		}
		m_ExpEmoteReqIdN = 0.0;
		int i = 0;
		while (i < m_Cues.Count())
		{
			DSBX_QA_TakeCue cue = m_Cues.Get(i);
			if (cue && !cue.m_Fired)
			{
				cue.m_Fired = true;
			}
			i = i + 1;
		}
		m_PendingCuesN = 0.0;
		RestoreAllowDamage();
		term.m_RestoreFrame = FrameN();
		term.m_Restored = true;
		term.m_CleanupEndFrame = FrameN();
		term.m_CleanupEndTickMs = NowMs();
		term.m_AllowDmgPostB = m_AllowDmgPostB;
		term.m_CleanupDone = true;
		EmitNotify(takeId, state, origin);
		EmitState();
	}

	void RestoreAllowDamage()
	{
		if (m_Director)
		{
			m_Director.SetAllowDamage(m_AllowDmgSaved != 0.0);
			m_AllowDmgPostB = BoolF(m_Director.GetAllowDamage());
			m_RestorationsN = m_RestorationsN + 1.0;
		}
	}

	void EmitNotify(string takeId, string state, string origin)
	{
		if (!LeaseOk())
		{
			return;
		}
		Param4<int, string, string, string> p = new Param4<int, string, string, string>(m_Epoch, takeId, state, origin);
		g_Game.RPCSingleParam(null, DSBX_QA_RPC_TAKE_STOP_NOTIFY, p, true, m_ClientIdentity);
	}

	void EmitState()
	{
		if (!LeaseOk())
		{
			return;
		}
		Param5<int, string, string, string, string> p = new Param5<int, string, string, string, string>(m_Epoch, m_ActiveTakeId, m_ActiveState, m_ActiveOrigin, m_DirectorId);
		g_Game.RPCSingleParam(null, DSBX_QA_RPC_TAKE_STATE, p, true, m_ClientIdentity);
		m_CliStateSeq = m_CliStateSeq + 1.0;
	}

	void SendAck(DSBX_QA_TakeAck ack)
	{
		if (!LeaseOk())
		{
			return;
		}
		Param9<int, string, string, string, string, int, string, string, string> p = new Param9<int, string, string, string, string, int, string, string, string>(ack.m_Epoch, ack.m_TakeId, ack.m_State, ack.m_Origin, ack.m_RespClass, m_Epoch, m_ActiveTakeId, m_ActiveState, m_ActiveOrigin);
		g_Game.RPCSingleParam(null, DSBX_QA_RPC_TAKE_STOP_ACK, p, true, m_ClientIdentity);
		m_AckSentN = m_AckSentN + 1.0;
	}

	void SendGo(string takeId, int dispatchFrame)
	{
		if (!LeaseOk())
		{
			return;
		}
		Param6<int, string, string, int, float, float> p = new Param6<int, string, string, int, float, float>(m_Epoch, takeId, m_PathHashReq, dispatchFrame, NowMs(), m_SchedCliTickMs);
		g_Game.RPCSingleParam(null, DSBX_QA_RPC_TAKE_GO, p, true, m_ClientIdentity);
		m_GoSent = true;
		m_GoSendFrame = FrameN();
		m_GoSendTickMs = NowMs();
	}

	void SendReady(string takeId, string pathHash)
	{
		if (!LeaseOk())
		{
			return;
		}
		Param3<int, string, string> p = new Param3<int, string, string>(m_CliCachedEpoch, takeId, pathHash);
		g_Game.RPCSingleParam(null, DSBX_QA_RPC_TAKE_READY, p, true, null);
	}
	bool EnsureCam()
	{
		if (m_CliCam)
		{
			return true;
		}
		Object obj = g_Game.CreateObject("staticcamera", PathPos(0.0), true);
		Camera cam = Camera.Cast(obj);
		if (!cam)
		{
			if (obj)
			{
				g_Game.ObjectDelete(obj);
			}
			return false;
		}
		cam.SetActive(true);
		m_CliCam = cam;
		return true;
	}

	void ReleaseCam()
	{
		if (m_CliCam)
		{
			m_CliCam.SetActive(false);
		}
		m_CamActive = false;
	}

	void HideHud()
	{
		MissionGameplay mg = MissionGameplay.Cast(g_Game.GetMission());
		if (mg)
		{
			IngameHud hud = IngameHud.Cast(mg.GetHud());
			if (hud)
			{
				hud.ShowHudUI(false);
				hud.ShowQuickbarPlayer(false);
			}
		}
		m_HudHidden = true;
	}

	void RestoreHud()
	{
		MissionGameplay mg = MissionGameplay.Cast(g_Game.GetMission());
		if (mg)
		{
			IngameHud hud = IngameHud.Cast(mg.GetHud());
			if (hud)
			{
				hud.ShowHudUI(true);
				hud.ShowQuickbarPlayer(true);
			}
		}
		m_HudHidden = false;
	}

	vector CatmullV(vector p0, vector p1, vector p2, vector p3, float u)
	{
		float u2 = u * u;
		float u3 = u2 * u;
		vector a = p1 * 2.0;
		vector b = (p2 - p0) * u;
		vector c = (p0 * 2.0 - p1 * 5.0 + p2 * 4.0 - p3) * u2;
		vector d = (p1 * 3.0 - p0 - p2 * 3.0 + p3) * u3;
		return (a + b + c + d) * 0.5;
	}

	float CatmullF(float p0, float p1, float p2, float p3, float u)
	{
		float u2 = u * u;
		float u3 = u2 * u;
		float a = p1 * 2.0;
		float b = (p2 - p0) * u;
		float c = (p0 * 2.0 - p1 * 5.0 + p2 * 4.0 - p3) * u2;
		float d = (p1 * 3.0 - p0 - p2 * 3.0 + p3) * u3;
		return (a + b + c + d) * 0.5;
	}

	int PathSegment(float tMs)
	{
		int i = 0;
		while (i < m_PathT.Count() - 1)
		{
			if (tMs >= m_PathT.Get(i) && tMs <= m_PathT.Get(i + 1))
			{
				return i;
			}
			i = i + 1;
		}
		return m_PathT.Count() - 2;
	}

	float PathU(float tMs)
	{
		int i = PathSegment(tMs);
		float t0 = m_PathT.Get(i);
		float t1 = m_PathT.Get(i + 1);
		float span = t1 - t0;
		if (span <= 0.0)
		{
			return 0.0;
		}
		float u = (tMs - t0) / span;
		if (u < 0.0)
		{
			u = 0.0;
		}
		if (u > 1.0)
		{
			u = 1.0;
		}
		return u;
	}

	vector PathPos(float tMs)
	{
		if (tMs < 0.0)
		{
			tMs = 0.0;
		}
		if (tMs > TAKE_PATH_MS)
		{
			tMs = TAKE_PATH_MS;
		}
		int i = PathSegment(tMs);
		vector p1 = m_PathPos.Get(i);
		vector p2 = m_PathPos.Get(i + 1);
		vector p0 = p1;
		if (i > 0)
		{
			p0 = m_PathPos.Get(i - 1);
		}
		vector p3 = p2;
		if (i + 2 < m_PathPos.Count())
		{
			p3 = m_PathPos.Get(i + 2);
		}
		return CatmullV(p0, p1, p2, p3, PathU(tMs));
	}

	vector PathYpr(float tMs)
	{
		if (tMs < 0.0)
		{
			tMs = 0.0;
		}
		if (tMs > TAKE_PATH_MS)
		{
			tMs = TAKE_PATH_MS;
		}
		int i = PathSegment(tMs);
		vector p1 = m_PathYpr.Get(i);
		vector p2 = m_PathYpr.Get(i + 1);
		vector p0 = p1;
		if (i > 0)
		{
			p0 = m_PathYpr.Get(i - 1);
		}
		vector p3 = p2;
		if (i + 2 < m_PathYpr.Count())
		{
			p3 = m_PathYpr.Get(i + 2);
		}
		return CatmullV(p0, p1, p2, p3, PathU(tMs));
	}

	float PathFov(float tMs)
	{
		if (tMs < 0.0)
		{
			tMs = 0.0;
		}
		if (tMs > TAKE_PATH_MS)
		{
			tMs = TAKE_PATH_MS;
		}
		int i = PathSegment(tMs);
		float p1 = m_PathFov.Get(i);
		float p2 = m_PathFov.Get(i + 1);
		float p0 = p1;
		if (i > 0)
		{
			p0 = m_PathFov.Get(i - 1);
		}
		float p3 = p2;
		if (i + 2 < m_PathFov.Count())
		{
			p3 = m_PathFov.Get(i + 2);
		}
		return CatmullF(p0, p1, p2, p3, PathU(tMs));
	}

	void DeliverGo(float now)
	{
		int i = 0;
		while (i < m_GoQueue.Count())
		{
			DSBX_QA_TakeGo go = m_GoQueue.Get(i);
			if (go && !go.m_Delivered)
			{
				if (go.m_Held || m_HoldNextGo)
				{
					go.m_Held = true;
					i = i + 1;
					continue;
				}
				if (now - go.m_RecvTickMs < m_GoDelayMs)
				{
					i = i + 1;
					continue;
				}
				if (IsTerminalPair(go.m_Epoch, go.m_TakeId))
				{
					go.m_Delivered = true;
					m_StaleMsgIgnoredN = m_StaleMsgIgnoredN + 1.0;
					i = i + 1;
					continue;
				}
				if (go.m_PathHash != m_LoadedPathHash)
				{
					go.m_Delivered = true;
					m_StaleMsgIgnoredN = m_StaleMsgIgnoredN + 1.0;
					i = i + 1;
					continue;
				}
				if (go.m_SchedCliTickMs > 0.0 && now > go.m_SchedCliTickMs)
				{
					go.m_Delivered = true;
					m_LateGoIgnoredN = m_LateGoIgnoredN + 1.0;
					i = i + 1;
					continue;
				}
				go.m_Delivered = true;
				go.m_DeliverTickMs = now;
				m_CliCachedEpoch = go.m_Epoch;
				m_CliCachedTakeId = go.m_TakeId;
				m_CliCachedState = "rodando";
				m_CliCachedOrigin = "rpc";
				if (go.m_SchedCliTickMs > 0.0)
				{
					m_CliCachedOrigin = "common_time";
					m_GoSchedCliMs = go.m_SchedCliTickMs;
					m_CamPending = true;
				}
				else
				{
					m_GoSchedCliMs = 0.0;
					ActivateCam();
				}
				if (m_CliWatchJobId != "")
				{
					RowCli(m_CliWatchJobId, "go_deliver", "", BoolF(m_CamActive), BoolF(m_HudHidden), 0.0, 0.0, 0.0, 0.0, go.m_DispatchFrame, null);
				}
			}
			i = i + 1;
		}
	}

	void ActivateCam()
	{
		if (!LeaseOk())
		{
			return;
		}
		if (!EnsureCam())
		{
			return;
		}
		m_CliCam.SetActive(true);
		HideHud();
		m_CamActive = true;
		m_CamPending = false;
		m_GoDeliverStartMs = NowMs();
	}

	void TickCam(float now)
	{
		if (m_CamPending && m_GoSchedCliMs > 0.0 && now >= m_GoSchedCliMs)
		{
			ActivateCam();
		}
		if (!m_CamActive)
		{
			return;
		}
		if (!LeaseOk())
		{
			if (m_SafetyExitFrame <= 0.0)
			{
				m_SafetyLeaseAgeMs = m_Probe.LeaseAgeMs();
				ReleaseCam();
				RestoreHud();
				m_SafetyExitFrame = FrameN();
				if (m_CliWatchJobId != "")
				{
					RowCli(m_CliWatchJobId, "cli_safety_exit", "lease_expired", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, m_SafetyLeaseAgeMs, null);
				}
			}
			return;
		}
		float tMs = now - m_GoDeliverStartMs;
		if (tMs > TAKE_PATH_MS)
		{
			tMs = TAKE_PATH_MS;
		}
		m_CliCam.SetPosition(PathPos(tMs));
		m_CliCam.SetOrientation(PathYpr(tMs));
		m_CliCam.SetFOV(PathFov(tMs));
	}
	int KeyCodeOf(string name)
	{
		if (name == "kF9")
		{
			return KeyCode.KC_F9;
		}
		if (name == "kF10")
		{
			return KeyCode.KC_F10;
		}
		if (name == "kBackslash")
		{
			return KeyCode.KC_BACKSLASH;
		}
		if (name == "kRBracket")
		{
			return KeyCode.KC_RBRACKET;
		}
		return 0;
	}

	string KeyNameOf(int code)
	{
		if (code == KeyCode.KC_F9)
		{
			return "kF9";
		}
		if (code == KeyCode.KC_F10)
		{
			return "kF10";
		}
		if (code == KeyCode.KC_BACKSLASH)
		{
			return "kBackslash";
		}
		if (code == KeyCode.KC_RBRACKET)
		{
			return "kRBracket";
		}
		return "";
	}

	UAInput EnsureInput()
	{
		UAInputAPI api = GetUApi();
		if (!api)
		{
			return null;
		}
		UAInput input = api.GetInputByName(TAKE_ACTION);
		if (!input)
		{
			input = api.RegisterInput(TAKE_ACTION, "Sandbox stop", "core");
		}
		return input;
	}

	int CountConflicts(UAInputAPI api, TIntArray ids, int code, int skipId, string namesCsv, out string namesOut)
	{
		int conflicts = 0;
		namesOut = namesCsv;
		int i = 0;
		while (i < ids.Count())
		{
			int id = ids.Get(i);
			UAInput other = api.GetInputByID(id);
			if (other && other.ID() != skipId)
			{
				int origAlt = other.AlternativeIndex();
				int alt = 0;
				bool hit = false;
				while (alt < other.AlternativeCount())
				{
					other.SelectAlternative(alt);
					int k = 0;
					while (k < other.BindKeyCount())
					{
						if (other.GetBindKey(k) == code)
						{
							hit = true;
							break;
						}
						k = k + 1;
					}
					if (hit)
					{
						break;
					}
					alt = alt + 1;
				}
				other.SelectAlternative(origAlt);
				if (hit)
				{
					conflicts = conflicts + 1;
					if (namesOut != "")
					{
						namesOut = namesOut + ",";
					}
					namesOut = namesOut + other.NameHash().ToString();
				}
			}
			i = i + 1;
		}
		return conflicts;
	}

	void AuditCandidates(DSBX_QA_Result res, DSBX_QA_Args args)
	{
		string candidates = "";
		GetStr(args, "candidates", candidates);
		string actionName = "";
		GetStr(args, "action_name", actionName);
		UAInputAPI api = GetUApi();
		UAInput input = EnsureInput();
		TIntArray ids = new TIntArray();
		if (api)
		{
			api.GetActiveInputs(ids);
		}
		int checkedN = 0;
		int freeN = 0;
		int defConflicts = 0;
		string freeCsv = "";
		string defKey = "";
		string altKey = "";
		string conflictNames = "";
		int skipId = 0;
		int inputId = -1;
		if (input)
		{
			skipId = input.ID();
			inputId = skipId;
		}
		string cursor = candidates;
		while (cursor != "")
		{
			int comma = cursor.IndexOf(",");
			string item = cursor;
			if (comma >= 0)
			{
				item = cursor.Substring(0, comma);
				cursor = cursor.Substring(comma + 1, cursor.Length() - comma - 1);
			}
			else
			{
				cursor = "";
			}
			if (item != "")
			{
				checkedN = checkedN + 1;
				int code = KeyCodeOf(item);
				string names = "";
				int conflicts = CountConflicts(api, ids, code, skipId, "", names);
				if (conflicts == 0)
				{
					freeN = freeN + 1;
					if (freeCsv != "")
					{
						freeCsv = freeCsv + ",";
					}
					freeCsv = freeCsv + item;
					if (defKey == "")
					{
						defKey = item;
					}
					else if (altKey == "" && item != defKey)
					{
						altKey = item;
					}
				}
				else if (defKey == "")
				{
					defConflicts = conflicts;
					conflictNames = names;
				}
			}
		}
		if (defKey == "" && freeCsv != "")
		{
			defKey = freeCsv;
		}
		if (altKey == "" && defKey != "")
		{
			altKey = defKey;
		}
		string buildVersion = "";
		g_Game.GetVersion(buildVersion);
		res.read.has.Insert("payload");
		AddNum(res.read, "input_id", inputId);
		AddNum(res.read, "candidates_checked_n", checkedN);
		AddNum(res.read, "free_candidates_n", freeN);
		AddNum(res.read, "conflict_count_def", defConflicts);
		AddNum(res.read, "conflict_count_alt", 0.0);
		AddNum(res.read, "export_called_b", 0.0);
		AddStr(res.read, "selected_def_key", defKey);
		AddStr(res.read, "selected_alt_key", altKey);
		AddStr(res.read, "bound_keys_csv", freeCsv);
		AddStr(res.read, "conflicting_actions_csv", Trunc(conflictNames));
		AddStr(res.read, "build_version", Trunc(buildVersion));
	}
	bool IsTerminalPair(int epoch, string takeId)
	{
		return m_TerminalCache.Contains(PairKey(epoch, takeId));
	}

	void MarkTerminalPair(int epoch, string takeId)
	{
		m_TerminalCache.Set(PairKey(epoch, takeId), "1");
	}

	void CancelPendingOnNewerEpoch(int epoch)
	{
		if (epoch > m_CliCachedEpoch)
		{
			m_CliCachedEpoch = epoch;
			if (m_PendingOpen)
			{
				m_PendingOpen = false;
				m_PendingRetrySeq = 0;
			}
		}
	}
	void DoClockPing(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		float pingSeq = 0.0;
		GetNum(args, "ping_seq", pingSeq);
		res.read.has.Insert("payload");
		AddNum(res.read, "peer_frame", FrameN());
		AddNum(res.read, "peer_tick_ms", NowMs());
		AddNum(res.read, "dtsum_ms", DtsumMs());
		AddNum(res.read, "lease_ms", m_Probe.GetLeaseMs());
		AddNum(res.read, "last_ok_poll_ms", m_Probe.m_LastOkPollMs);
		AddStr(res.read, "peer_role", m_Probe.GetRole());
		AddStr(res.read, "observer_stamp", "dsbx-qa1+" + DSBX_QA_STAMP);
	}

	void DoKeyOp(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string opName = "";
		string actionName = "";
		string candidates = "";
		string targetKey = "";
		GetStr(args, "op", opName);
		GetStr(args, "action_name", actionName);
		GetStr(args, "candidates", candidates);
		GetStr(args, "target_key", targetKey);
		if (opName == "audit_candidates")
		{
			AuditCandidates(res, args);
			return;
		}
		UAInput input = EnsureInput();
		if (!input)
		{
			Fail(res, "input_unavailable");
			return;
		}
		string useKey = targetKey;
		if (useKey == "")
		{
			useKey = "kF9";
		}
		if (opName == "bind_key" || opName == "restore_bindings")
		{
			input.ClearDeviceBind(EUAINPUT_DEVICE_KEYBOARD);
			input.BindCombo(useKey);
			GetUApi().Export();
			string buildVersion = "";
			g_Game.GetVersion(buildVersion);
			res.read.has.Insert("payload");
			AddNum(res.read, "input_id", input.ID());
			AddNum(res.read, "candidates_checked_n", 0.0);
			AddNum(res.read, "free_candidates_n", 0.0);
			AddNum(res.read, "conflict_count_def", 0.0);
			AddNum(res.read, "conflict_count_alt", 0.0);
			AddNum(res.read, "export_called_b", 1.0);
			AddStr(res.read, "selected_def_key", useKey);
			AddStr(res.read, "selected_alt_key", useKey);
			AddStr(res.read, "bound_keys_csv", useKey);
			AddStr(res.read, "conflicting_actions_csv", "");
			AddStr(res.read, "build_version", Trunc(buildVersion));
			return;
		}
		Reject(res, "bad_args");
	}
	void FillSceneRead(DSBX_QA_Result res)
	{
		float a1err = 0.0;
		float a2err = 0.0;
		float wardrobeB = 0.0;
		float personaB = 0.0;
		DSBX_QA_TakeActor a1 = FindActor("actor_1");
		DSBX_QA_TakeActor a2 = FindActor("actor_2");
		if (a1 && a1.m_Ent)
		{
			a1err = Dist2(a1.m_Ent.GetPosition(), a1.m_Mark);
			wardrobeB = 1.0;
			personaB = BoolF(a1.m_Ent.IsKindOf(a1.m_Class));
		}
		if (a2 && a2.m_Ent)
		{
			a2err = Dist2(a2.m_Ent.GetPosition(), a2.m_Mark);
			wardrobeB = wardrobeB + 1.0;
			personaB = personaB + BoolF(a2.m_Ent.IsKindOf(a2.m_Class));
		}
		float dmgB = 0.0;
		float health = 0.0;
		float aliveB = 0.0;
		float blockB = 0.0;
		if (m_Director)
		{
			dmgB = BoolF(m_Director.GetAllowDamage());
			health = m_Director.GetHealth01("", "");
			aliveB = BoolF(m_Director.IsAlive());
			if (m_Director.GetMeleeFightLogic())
			{
				blockB = BoolF(m_Director.GetMeleeFightLogic().IsInBlock());
			}
		}
		string adapterVer = "";
		float observerB = 0.0;
		if (DSBX_QA_ActorRegistry.IsAvailable())
		{
			observerB = 1.0;
			adapterVer = "dsbx-qa-exp1+" + DSBX_QA_ActorRegistry.GetAdapterStamp();
		}
		m_ObserverOkB = observerB;
		float termFrame = 0.0;
		float termTick = 0.0;
		float termLeaseAge = 0.0;
		float restoreFrame = 0.0;
		float cleanupFrame = 0.0;
		string termTakeId = m_ActiveTakeId;
		string termState = m_ActiveState;
		string termOrigin = m_ActiveOrigin;
		if (termTakeId != "")
		{
			string key = PairKey(m_Epoch, termTakeId);
			if (m_Terminals.Contains(key))
			{
				DSBX_QA_TakeTerminal term = m_Terminals.Get(key);
				if (term)
				{
					termFrame = term.m_TermFrame;
					termTick = term.m_TermTickMs;
					termLeaseAge = term.m_TermLeaseAgeMs;
					restoreFrame = term.m_RestoreFrame;
					cleanupFrame = term.m_CleanupEndFrame;
					termState = term.m_State;
					termOrigin = term.m_Origin;
				}
			}
		}
		res.read.has.Insert("payload");
		AddNum(res.read, "scene_ok_b", m_SceneOkB);
		AddNum(res.read, "observer_ok_b", observerB);
		AddNum(res.read, "actors_count_n", m_ActorsCountN);
		AddNum(res.read, "extra_entities_n", m_ExtraEntitiesN);
		AddNum(res.read, "actor1_mark_err_m", a1err);
		AddNum(res.read, "actor2_mark_err_m", a2err);
		AddNum(res.read, "wardrobe_match_b", BoolF(wardrobeB >= 2.0));
		AddNum(res.read, "persona_match_b", BoolF(personaB >= 2.0));
		AddNum(res.read, "director_allow_dmg_b", dmgB);
		AddNum(res.read, "director_health", health);
		AddNum(res.read, "director_alive_b", aliveB);
		AddNum(res.read, "director_in_block_b", blockB);
		AddNum(res.read, "pending_cues_n", m_PendingCuesN);
		AddNum(res.read, "exp_emote_req_id_n", m_ExpEmoteReqIdN);
		AddNum(res.read, "future_cues_fired_n", m_FutureCuesFiredN);
		AddNum(res.read, "srv_key_rpc_recv_n", m_SrvKeyRecvN);
		AddNum(res.read, "srv_key_rpc_rejected_n", m_SrvKeyRejectedN);
		AddNum(res.read, "transitions_n", m_TransitionsN);
		AddNum(res.read, "restorations_n", m_RestorationsN);
		AddNum(res.read, "ack_sent_n", m_AckSentN);
		AddNum(res.read, "held_acks_n", m_HeldAcks.Count());
		AddNum(res.read, "srv_epoch", m_Epoch);
		AddNum(res.read, "last_ok_poll_ms", m_Probe.m_LastOkPollMs);
		AddNum(res.read, "lease_ms", m_Probe.GetLeaseMs());
		AddNum(res.read, "term_frame", termFrame);
		AddNum(res.read, "term_tick_ms", termTick);
		AddNum(res.read, "term_lease_age_ms", termLeaseAge);
		AddNum(res.read, "restore_frame", restoreFrame);
		AddNum(res.read, "cleanup_end_frame", cleanupFrame);
		AddStr(res.read, "active_take_id", termTakeId);
		AddStr(res.read, "take_state", termState);
		AddStr(res.read, "take_origin", termOrigin);
		AddStr(res.read, "director_id", m_DirectorId);
		AddStr(res.read, "director_engine_uid", m_DirectorEngineUid);
		AddStr(res.read, "reg_engine_uid", m_RegEngineUid);
		AddStr(res.read, "sender_engine_uid", m_LastSenderEngineUid);
		AddStr(res.read, "payload_sender_id", m_LastPayloadSenderId);
		AddStr(res.read, "observer_stamp", "dsbx-qa1+" + DSBX_QA_STAMP);
		AddStr(res.read, "adapter_ver", adapterVer);
	}

	void DoScenePrep(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string action = "";
		string takeId = "";
		string directorId = "";
		string engineUid = "";
		GetStr(args, "op", action);
		GetStr(args, "take_id", takeId);
		GetStr(args, "director_id", directorId);
		GetStr(args, "director_engine_uid", engineUid);
		float dmgPre = 0.0;
		float capable = 0.0;
		float present = 0.0;
		float spawnInf = 0.0;
		float emoteInitial = 0.0;
		float emotePending = 0.0;
		float emoteFuture = 0.0;
		GetNum(args, "director_allow_dmg_pre_b", dmgPre);
		GetNum(args, "actor_capable_b", capable);
		GetNum(args, "director_present_b", present);
		GetNum(args, "spawn_infected_b", spawnInf);
		GetNum(args, "emote_initial_id", emoteInitial);
		GetNum(args, "emote_pending_id", emotePending);
		GetNum(args, "emote_future_id", emoteFuture);
		if (action == "apply" || action == "reset")
		{
			if (!LeaseOk())
			{
				Fail(res, "lease_expired");
				return;
			}
		}
		if (action == "apply")
		{
			m_AllowDmgPreB = dmgPre;
			m_ActorCapableB = capable;
			m_DirectorPresentB = present;
			m_SpawnInfectedB = spawnInf;
			m_TakeId = takeId;
			m_DirectorId = directorId;
			if (engineUid != "")
			{
				m_DirectorEngineUid = engineUid;
			}
			SpawnScene();
			m_ExtraEntitiesN = BoolF(m_Zombie != null);
			if (emoteInitial > 0.0 && FindActor("actor_2"))
			{
				EmoteManager em0 = FindActor("actor_2").m_Ent.GetEmoteManager();
				if (em0)
				{
					em0.PlayEmote((int)emoteInitial);
				}
			}
		}
		else if (action == "reset")
		{
			ReleaseScene();
			m_TakeId = takeId;
			m_DirectorId = directorId;
			if (engineUid != "")
			{
				m_DirectorEngineUid = engineUid;
			}
			m_ActiveTakeId = "";
			m_ActiveState = "vacia";
			m_ActiveOrigin = "";
			m_TakeArmed = false;
			m_TerminalRegistered = false;
		}
		else if (action == "verify")
		{
			m_ObserverOkB = BoolF(DSBX_QA_ActorRegistry.IsAvailable());
			DSBX_QA_TakeActor av = FindActor("actor_2");
			if (av && av.m_Ent)
			{
				m_ExpEmoteReqIdN = DSBX_QA_ActorRegistry.Get().PendingEmote(av.m_Ent);
			}
		}
		else if (action == "set_director")
		{
			m_DirectorId = directorId;
			if (engineUid != "")
			{
				m_DirectorEngineUid = engineUid;
				m_RegEngineUid = engineUid;
			}
			else
			{
				m_RegEngineUid = m_DirectorEngineUid;
			}
		}
		else if (action == "restart_epoch")
		{
			m_Epoch = m_Epoch + 1;
			m_TerminalRegistered = false;
			m_TakeArmed = false;
			m_ActiveState = "vacia";
			m_ActiveOrigin = "";
		}
		else if (action == "release_held_ack")
		{
			int i = 0;
			while (i < m_HeldAcks.Count())
			{
				SendAck(m_HeldAcks.Get(i));
				i = i + 1;
			}
			m_HeldAcks.Clear();
		}
		else if (action == "perturb_fixture")
		{
			DSBX_QA_TakeActor pa = FindActor("actor_1");
			if (pa && pa.m_Ent)
			{
				vector pp = pa.m_Ent.GetPosition();
				pa.m_Ent.SetPosition(pp + Vector(2.5, 0.0, 0.0));
				DressItem(pa.m_Ent, "Body", "TShirt_Green");
			}
			m_ExtraEntitiesN = m_ExtraEntitiesN + 1.0;
		}
		else if (action == "status")
		{
		}
		else
		{
			Reject(res, "bad_args");
			return;
		}
		FillSceneRead(res);
	}
	void FillCamRead(DSBX_QA_Result res)
	{
		float yawDeg = 0.0;
		float pitchDeg = 0.0;
		if (m_CliCam)
		{
			vector o = m_CliCam.GetOrientation();
			yawDeg = o[0];
			pitchDeg = o[1];
		}
		else
		{
			vector d = g_Game.GetCurrentCameraDirection();
			yawDeg = Math.Atan2(d[0], d[2]) * Math.RAD2DEG;
			pitchDeg = Math.Asin(d[1]) * Math.RAD2DEG;
		}
		float menuB = 0.0;
		float chatB = 0.0;
		if (g_Game.GetUIManager())
		{
			menuB = BoolF(g_Game.GetUIManager().IsMenuOpen(MENU_INGAME));
			chatB = BoolF(g_Game.GetUIManager().IsMenuOpen(MENU_CHAT_INPUT));
		}
		float quickFlagB = 0.0;
		float quickVisB = 0.0;
		MissionGameplay mg = MissionGameplay.Cast(g_Game.GetMission());
		if (mg)
		{
			IngameHud hud = IngameHud.Cast(mg.GetHud());
			if (hud)
			{
				quickFlagB = BoolF(hud.GetHudVisibility().IsContextFlagActive(EHudContextFlags.QUICKBAR_HIDE));
				Widget qw = hud.DsbxGetQuickbarWidget();
				if (qw)
				{
					quickVisB = BoolF(qw.IsVisible());
				}
			}
		}
		res.read.has.Insert("payload");
		AddNum(res.read, "cam_ready_b", BoolF(m_CamReady));
		AddNum(res.read, "sandbox_cam_active_b", BoolF(m_CamActive));
		AddNum(res.read, "hud_hidden_b", BoolF(m_HudHidden));
		AddNum(res.read, "quickbar_hidden_b", BoolF(quickFlagB != 0.0 || quickVisB == 0.0));
		AddNum(res.read, "menu_open_b", menuB);
		AddNum(res.read, "chat_open_b", chatB);
		AddNum(res.read, "pending_stop_b", BoolF(m_PendingOpen));
		AddNum(res.read, "late_go_ignored_n", m_LateGoIgnoredN);
		AddNum(res.read, "stale_msg_ignored_n", m_StaleMsgIgnoredN);
		AddNum(res.read, "cli_cached_epoch", m_CliCachedEpoch);
		AddNum(res.read, "last_ok_poll_ms", m_Probe.m_LastOkPollMs);
		AddNum(res.read, "lease_ms", m_Probe.GetLeaseMs());
		AddNum(res.read, "cam_yaw_deg", yawDeg);
		AddNum(res.read, "cam_pitch_deg", pitchDeg);
		AddNum(res.read, "go_delay_ms", m_GoDelayMs);
		AddNum(res.read, "safety_exit_frame", m_SafetyExitFrame);
		AddNum(res.read, "safety_lease_age_ms", m_SafetyLeaseAgeMs);
		AddNum(res.read, "cli_state_seq", m_CliStateSeq);
		AddNum(res.read, "cli_state_recv_tick_ms", m_CliStateRecvTickMs);
		AddStr(res.read, "loaded_path_hash", m_LoadedPathHash);
		AddStr(res.read, "cli_cached_take_id", m_CliCachedTakeId);
		AddStr(res.read, "cli_cached_state", m_CliCachedState);
		AddStr(res.read, "pending_stop_take_id", m_PendingTakeId);
		AddStr(res.read, "cli_cached_origin", m_CliCachedOrigin);
		AddStr(res.read, "cli_cached_director_id", m_CliCachedDirectorId);
	}

	void DoCamPrep(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string action = "";
		string takeId = "";
		string pathHash = "";
		string pathSpec = "";
		string cachedTakeId = "";
		string spoofSenderId = "";
		string uiBlocker = "";
		GetStr(args, "op", action);
		GetStr(args, "take_id", takeId);
		GetStr(args, "path_hash", pathHash);
		GetStr(args, "path_spec", pathSpec);
		GetStr(args, "cached_take_id", cachedTakeId);
		GetStr(args, "spoof_sender_id", spoofSenderId);
		GetStr(args, "ui_blocker", uiBlocker);
		float cachedEpoch = 0.0;
		float holdGoB = 0.0;
		float goDelayMs = 0.0;
		GetNum(args, "cached_epoch", cachedEpoch);
		GetNum(args, "hold_go_b", holdGoB);
		GetNum(args, "go_delay_ms", goDelayMs);
		if (action == "load_path")
		{
			if (pathHash == "")
			{
				Reject(res, "bad_args");
				return;
			}
			m_LoadedPathHash = pathHash;
			m_PathSpec = Trunc(pathSpec);
			m_CamReady = true;
			m_TakeId = takeId;
			m_CliCachedTakeId = takeId;
			SendReady(takeId, pathHash);
		}
		else if (action == "clear_path")
		{
			m_LoadedPathHash = "";
			m_PathSpec = "";
			m_CamReady = false;
		}
		else if (action == "set_cache")
		{
			m_CliCachedTakeId = cachedTakeId;
			m_CliCachedEpoch = (int)cachedEpoch;
			m_CliCachedState = "cache";
		}
		else if (action == "set_ui_blocker")
		{
			m_UiBlocker = uiBlocker;
			if (uiBlocker == "menu")
			{
				if (g_Game.GetUIManager())
				{
					g_Game.GetUIManager().EnterScriptedMenu(MENU_INGAME, null);
				}
			}
			else if (uiBlocker == "chat")
			{
				MissionGameplay mg = MissionGameplay.Cast(g_Game.GetMission());
				if (mg)
				{
					mg.ShowChat();
				}
			}
			else if (uiBlocker == "none")
			{
				if (g_Game.GetUIManager())
				{
					g_Game.GetUIManager().CloseMenu(MENU_CHAT_INPUT);
					g_Game.GetUIManager().CloseMenu(MENU_INGAME);
				}
			}
		}
		else if (action == "hold_next_go")
		{
			m_HoldNextGo = holdGoB != 0.0;
			m_HoldGoB = m_HoldNextGo;
		}
		else if (action == "release_held_go")
		{
			m_HoldNextGo = false;
			m_HoldGoB = false;
			int i = 0;
			while (i < m_GoQueue.Count())
			{
				DSBX_QA_TakeGo go = m_GoQueue.Get(i);
				if (go)
				{
					go.m_Held = false;
				}
				i = i + 1;
			}
		}
		else if (action == "deliver_stale_msg")
		{
			DSBX_QA_TakeGo stale = new DSBX_QA_TakeGo();
			stale.m_Epoch = m_CliCachedEpoch;
			stale.m_TakeId = m_CliCachedTakeId;
			stale.m_PathHash = m_LoadedPathHash;
			stale.m_RecvTickMs = NowMs() - 100000.0;
			stale.m_SchedCliTickMs = 0.0;
			m_GoQueue.Insert(stale);
			MarkTerminalPair(stale.m_Epoch, stale.m_TakeId);
			m_StaleMsgIgnoredN = m_StaleMsgIgnoredN + 1.0;
		}
		else if (action == "reactivate_cam")
		{
			if (LeaseOk())
			{
				m_LoadedPathHash = pathHash;
				m_CamReady = true;
				ActivateCam();
			}
		}
		else if (action == "set_sender_id")
		{
			m_SpoofSenderId = spoofSenderId;
		}
		else if (action == "set_go_delay")
		{
			m_GoDelayMs = goDelayMs;
		}
		else if (action == "status")
		{
		}
		else
		{
			Reject(res, "bad_args");
			return;
		}
		FillCamRead(res);
	}
	bool CamReadyFor(int epoch, string takeId, string pathHash)
	{
		string key = PairKey(epoch, takeId);
		if (!m_ClientReady.Contains(key))
		{
			return false;
		}
		return m_ClientReady.Get(key) == pathHash;
	}

	void DispatchActors()
	{
		float f = FrameN();
		float t = NowMs();
		DSBX_QA_TakeActor a1 = FindActor("actor_1");
		if (a1 && a1.m_Ent)
		{
			DSBX_QA_ActorRegistry.Get().SetBehaviour(a1.m_Ent, "ONCE");
			DSBX_QA_ActorRegistry.Get().AddWaypoint(a1.m_Ent, a1.m_Dest);
			m_DispatchFrame1 = f;
			m_DispatchDone1 = true;
			RowArm(m_ArmJobId, "dispatch", "actor_1", m_ActiveState + ":" + m_ActiveOrigin, f, t, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0);
		}
		DSBX_QA_TakeActor a2 = FindActor("actor_2");
		if (a2 && a2.m_Ent)
		{
			m_DispatchFrame2 = f;
			m_DispatchDone2 = true;
			RowArm(m_ArmJobId, "dispatch", "actor_2", m_ActiveState + ":" + m_ActiveOrigin, f, t, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0);
		}
		m_EffectiveStartMs = t;
		m_EffectiveStartDtsum = DtsumMs();
	}

	void DoArm(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string takeId = "";
		string pathHash = "";
		string mode = "";
		string stopInject = "";
		GetStr(args, "take_id", takeId);
		GetStr(args, "path_hash", pathHash);
		GetStr(args, "mode", mode);
		GetStr(args, "stop_inject", stopInject);
		float armDelayMs = 200.0;
		float schedSrv = 0.0;
		float schedCli = 0.0;
		float postStopWatch = 1500.0;
		float netDelay = 0.0;
		GetNum(args, "arm_delay_ms", armDelayMs);
		GetNum(args, "sched_srv_tick_ms", schedSrv);
		GetNum(args, "sched_cli_tick_ms", schedCli);
		GetNum(args, "post_stop_watch_ms", postStopWatch);
		GetNum(args, "net_delay_ms", netDelay);
		if (mode != "rpc" && mode != "common_time")
		{
			Reject(res, "bad_args");
			return;
		}
		if (takeId == "")
		{
			Reject(res, "bad_args");
			return;
		}
		if (!LeaseOk())
		{
			Fail(res, "lease_expired");
			return;
		}
		if (!CamReadyFor(m_Epoch, takeId, pathHash))
		{
			Fail(res, "cam_not_ready");
			return;
		}
		if (m_SceneOkB == 0.0)
		{
			Fail(res, "scene_not_ready");
			return;
		}
		if (!DSBX_QA_ActorRegistry.IsAvailable())
		{
			Fail(res, "observer_not_ready");
			return;
		}
		if (m_ActorCapableB == 0.0)
		{
			Fail(res, "actor_incapable");
			return;
		}
		if (m_DirectorPresentB == 0.0 || !m_Director)
		{
			Fail(res, "no_director");
			return;
		}
		string jobId = op.op_id;
		string err = m_Jobs.StartJob(this, jobId, TAKE_RESOURCE_ARM, m_ArmNcol, m_ArmScol, TAKE_PAGE_SIZE, TAKE_MAX_ROWS, TAKE_MAX_MS, "stop");
		if (err != "")
		{
			Reject(res, err);
			return;
		}
		DSBX_QA_Job job = m_Jobs.GetJob(jobId);
		if (job)
		{
			job.m_ExtHandlesDeadman = true;
		}
		m_ArmJobId = jobId;
		m_ArmMode = mode;
		m_StopInject = stopInject;
		m_PathHashReq = pathHash;
		m_ArmDelayMs = armDelayMs;
		m_SchedSrvTickMs = schedSrv;
		m_SchedCliTickMs = schedCli;
		m_PostStopWatchMs = postStopWatch;
		m_ArmStartMs = NowMs();
		m_GoSent = false;
		m_DispatchDone1 = false;
		m_DispatchDone2 = false;
		m_GoSendFrame = 0.0;
		m_GoSendTickMs = 0.0;
		m_StopObsFrame = 0.0;
		m_TerminalAtMs = 0.0;
		m_PostStopEndTickMs = 0.0;
		m_ActiveTakeId = takeId;
		m_ActiveState = "armada";
		m_ActiveOrigin = mode;
		m_TakeArmed = true;
		m_TerminalRegistered = false;
		m_TakeId = takeId;
		m_ExpEmoteReqIdN = 0.0;
		m_FutureCuesFiredN = 0.0;
		m_PendingCuesN = 3.0;
		int ci = 0;
		while (ci < m_Cues.Count())
		{
			DSBX_QA_TakeCue cue = m_Cues.Get(ci);
			if (cue)
			{
				cue.m_Fired = false;
			}
			ci = ci + 1;
		}
		float dmgB = 0.0;
		float health = 0.0;
		if (m_Director)
		{
			dmgB = BoolF(m_Director.GetAllowDamage());
			health = m_Director.GetHealth01("", "");
		}
		RowArm(jobId, "arm_ready", takeId, m_ActiveState + ":" + m_ActiveOrigin, dmgB, health, m_PendingCuesN, m_ExpEmoteReqIdN, schedSrv, schedCli, m_FutureCuesFiredN, 0.0, 0.0, 0.0, 0.0);
		if (mode == "rpc")
		{
			DispatchActors();
			SendGo(takeId, FrameN());
			RowArm(jobId, "go_sent", takeId, m_ActiveState + ":" + m_ActiveOrigin, m_GoSendFrame, m_GoSendTickMs, m_PendingCuesN, m_ExpEmoteReqIdN, schedSrv, schedCli, m_FutureCuesFiredN, 0.0, 0.0, 0.0, 0.0);
			m_ActiveState = "rodando";
		}
		else
		{
			SendGo(takeId, 0);
			RowArm(jobId, "go_sent", takeId, m_ActiveState + ":" + m_ActiveOrigin, m_GoSendFrame, m_GoSendTickMs, m_PendingCuesN, m_ExpEmoteReqIdN, schedSrv, schedCli, m_FutureCuesFiredN, 0.0, 0.0, 0.0, 0.0);
		}
		m_Jobs.FillStartRead(res.read, jobId, TAKE_RESOURCE_ARM);
	}
	void DoCliWatch(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string takeId = "";
		GetStr(args, "take_id", takeId);
		float watchMs = 30000.0;
		float keyDelayMs = 0.0;
		float retryHoldB = 0.0;
		GetNum(args, "watch_ms", watchMs);
		GetNum(args, "key_delay_ms", keyDelayMs);
		GetNum(args, "retry_hold_b", retryHoldB);
		if (watchMs <= 0.0)
		{
			Reject(res, "bad_args");
			return;
		}
		string jobId = op.op_id;
		float maxMs = watchMs + 10000.0;
		if (maxMs > TAKE_MAX_MS)
		{
			maxMs = TAKE_MAX_MS;
		}
		string err = m_Jobs.StartJob(this, jobId, TAKE_RESOURCE_CLI, m_CliNcol, m_CliScol, TAKE_PAGE_SIZE, TAKE_MAX_ROWS, maxMs, "continue");
		if (err != "")
		{
			Reject(res, err);
			return;
		}
		m_CliWatchJobId = jobId;
		m_CliWatchMs = watchMs;
		m_KeyDelayMs = keyDelayMs;
		m_RetryHoldB = retryHoldB != 0.0;
		if (takeId != "")
		{
			m_CliCachedTakeId = takeId;
		}
		m_Jobs.FillStartRead(res.read, jobId, TAKE_RESOURCE_CLI);
	}

	void DoSrvWatch(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string takeId = "";
		GetStr(args, "take_id", takeId);
		float watchMs = 30000.0;
		GetNum(args, "watch_ms", watchMs);
		if (watchMs <= 0.0)
		{
			Reject(res, "bad_args");
			return;
		}
		string jobId = op.op_id;
		float maxMs = watchMs + 10000.0;
		if (maxMs > TAKE_MAX_MS)
		{
			maxMs = TAKE_MAX_MS;
		}
		string err = m_Jobs.StartJob(this, jobId, TAKE_RESOURCE_SRV, m_SrvNcol, m_SrvScol, TAKE_PAGE_SIZE, TAKE_MAX_ROWS, maxMs, "continue");
		if (err != "")
		{
			Reject(res, err);
			return;
		}
		m_SrvWatchJobId = jobId;
		m_SrvWatchMs = watchMs;
		if (takeId != "")
		{
			m_TakeId = takeId;
		}
		m_Jobs.FillStartRead(res.read, jobId, TAKE_RESOURCE_SRV);
	}
	void DoStop(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string takeId = "";
		string origin = "";
		GetStr(args, "take_id", takeId);
		GetStr(args, "origin", origin);
		if (takeId == "")
		{
			Reject(res, "bad_args");
			return;
		}
		string key = PairKey(m_Epoch, takeId);
		bool alreadyTerminal = false;
		if (m_Terminals.Contains(key))
		{
			DSBX_QA_TakeTerminal old = m_Terminals.Get(key);
			if (old && old.m_State != "armada" && old.m_State != "rodando" && old.m_State != "")
			{
				alreadyTerminal = true;
			}
		}
		if (!alreadyTerminal)
		{
			TransitionTerminal(takeId, "parada", origin);
		}
		float takeDtsum = DtsumMs() - m_EffectiveStartDtsum;
		res.read.has.Insert("payload");
		AddNum(res.read, "srv_frame", FrameN());
		AddNum(res.read, "srv_tick_ms", NowMs());
		AddNum(res.read, "dtsum_ms", DtsumMs());
		AddNum(res.read, "take_dtsum_ms", takeDtsum);
		AddNum(res.read, "transitions_n", m_TransitionsN);
		AddNum(res.read, "restorations_n", m_RestorationsN);
		AddNum(res.read, "allow_dmg_post_b", m_AllowDmgPostB);
		AddNum(res.read, "pending_cues_n", m_PendingCuesN);
		AddNum(res.read, "exp_emote_req_id_n", m_ExpEmoteReqIdN);
		AddNum(res.read, "future_cues_fired_n", m_FutureCuesFiredN);
		AddStr(res.read, "take_state", m_ActiveState);
		AddStr(res.read, "take_origin", m_ActiveOrigin);
	}
}

// Acceso de solo lectura a la barra rapida del HUD para la lectura de S-toma (IngameHud.m_QuickbarWidget es protected,
// P:/scripts/5_mission/gui/ingamehud.c:28). No cambia nada del HUD.
modded class IngameHud
{
	Widget DsbxGetQuickbarWidget()
	{
		return m_QuickbarWidget;
	}
}
