class DSBX_TakeActorMark
{
	string actor_id;
	string kind;
	int lo_ms;
	int hi_ms;
	int awake;
	int fto;
	int halt;
}

class DSBX_TakeEngine : Managed
{
	string Prepare(DSBX_Peer peer, DSBX_Args args) { return "unknown_verb"; }
	string Arm(DSBX_Peer peer, DSBX_Args args) { return "unknown_verb"; }
	string Go(DSBX_Peer peer, DSBX_Args args) { return "unknown_verb"; }
	string Stop(DSBX_Peer peer, DSBX_Args args) { return "unknown_verb"; }
	string ReadJson() { return ""; }
	string SkewJson(DSBX_Args args, out string rejectReason) { rejectReason = "unknown_verb"; return ""; }
	string CamLoad(DSBX_Peer peer, DSBX_Args args) { return "unknown_verb"; }
	string ReadyJson() { return ""; }
	void OnRpc(PlayerIdentity sender, int rpcType, ParamsReadContext ctx) {}
	void OnEpochChanged(string newEpoch) {}
	void Tick(float timeslice) {}
	void Shutdown() {}
}

class DSBX_TakeEngineRegistry
{
	protected static ref DSBX_TakeEngine s_Server;
	protected static ref DSBX_TakeEngine s_Client;

	static void RegisterServer(DSBX_TakeEngine engine)
	{
		if (engine)
		{
			s_Server = engine;
		}
	}

	static DSBX_TakeEngine GetServer()
	{
		if (!s_Server)
		{
			s_Server = new DSBX_TakeEngine();
		}
		return s_Server;
	}

	static void RegisterClient(DSBX_TakeEngine engine)
	{
		if (engine)
		{
			s_Client = engine;
		}
	}

	static DSBX_TakeEngine GetClient()
	{
		if (!s_Client)
		{
			s_Client = new DSBX_TakeEngine();
		}
		return s_Client;
	}
}
