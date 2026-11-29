class DSBX_QA_X_Map : DSBX_QA_Ext
{
	int m_SpawnSeqN;
	int m_NextRefN;
	int m_CensusIdsB;
	// Adenda 24-nov: sea_b clasifica con umbral fijo 1,0 m; la marea solo se publica.
	static const float DSBX_QA_SEA_CLASS_M = 1.0;
	ref array<Object> m_LiveObjs;
	ref array<int> m_LiveRefs;
	ref array<Object> m_SeenObjs;
	ref array<int> m_SeenRefs;
	// Censo posterior diferido: el motor aplica ObjectDelete al cerrar el frame,
	// asi que la consulta del frame siguiente es la unica que puede acreditar la
	// limpieza.  La continuacion tiene propietario explicito: guarda la op y el
	// resultado pendientes y se cierra (una sola vez) en OnTick.  Se sondea cada
	// frame +1..+K comparando el puntero del objeto propio; si aun sigue a K se
	// emite el censo honesto (nunca se falsifica).
	static const int DSBX_QA_DEL_WAIT_K = 10;
	bool m_PostPending;
	DSBX_QA_Op m_PostOp;
	ref DSBX_QA_Result m_PostRes;
	vector m_PostCensusPos;
	int m_PostDelFrame;
	int m_PostWaitN;
	Object m_PostOwnObj;
	string m_PostTrace;

	void DSBX_QA_X_Map()
	{
		m_SpawnSeqN = 0;
		m_NextRefN = 1;
		m_CensusIdsB = 1;
		m_LiveObjs = new array<Object>();
		m_LiveRefs = new array<int>();
		m_SeenObjs = new array<Object>();
		m_SeenRefs = new array<int>();
		m_PostPending = false;
		m_PostOp = null;
		m_PostRes = null;
		m_PostCensusPos = Vector(0, 0, 0);
		m_PostDelFrame = 0;
		m_PostWaitN = 0;
		m_PostOwnObj = null;
		m_PostTrace = "";
	}

	override void Init(DSBX_QA_Probe probe)
	{
		super.Init(probe);
	}

	override bool Handles(string verb, string role)
	{
		if (role != "server")
		{
			return false;
		}
		if (verb == "map_world_read" || verb == "map_feature_locate" || verb == "map_place_ground")
		{
			return true;
		}
		return false;
	}

	override void OnStartOp(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		if (op.verb == "map_world_read")
		{
			DoWorldRead(args, res);
			return;
		}
		if (op.verb == "map_feature_locate")
		{
			DoFeatureLocate(args, res);
			return;
		}
		if (op.verb == "map_place_ground")
		{
			DoPlaceGround(op, args, res);
			return;
		}
		res.status = "rejected";
		res.reason = "unknown_verb";
	}

	override void OnTick(float timeslice)
	{
		if (!m_PostPending)
		{
			return;
		}
		if (!m_Probe)
		{
			m_PostPending = false;
			m_PostOp = null;
			m_PostRes = null;
			m_PostOwnObj = null;
			m_PostTrace = "";
			return;
		}
		if (!m_PostOp || !m_PostRes)
		{
			// Estado invalido: salida terminal unica, libera el slot.
			m_PostPending = false;
			m_PostOp = null;
			m_PostRes = null;
			m_PostOwnObj = null;
			m_PostTrace = "";
			m_Probe.AbortExtJob("pending_state_lost");
			return;
		}
		int waited = m_Probe.m_Frame - m_PostDelFrame;
		if (waited < 1)
		{
			// Aun en el frame del borrado: el motor no ha cerrado el frame.
			m_Probe.KeepExtJob();
			return;
		}
		if (waited > DSBX_QA_DEL_WAIT_K)
		{
			waited = DSBX_QA_DEL_WAIT_K;
		}
		array<Object> postObjs = new array<Object>();
		array<CargoBase> postCargo = new array<CargoBase>();
		g_Game.GetObjectsAtPosition(m_PostCensusPos, 2.0, postObjs, postCargo);
		bool ownPresent = false;
		int pi = 0;
		while (pi < postObjs.Count())
		{
			if (m_PostOwnObj && postObjs.Get(pi) == m_PostOwnObj)
			{
				ownPresent = true;
				break;
			}
			pi = pi + 1;
		}
		m_PostWaitN = waited;
		string seg = "f" + waited + ":";
		if (ownPresent)
		{
			seg = seg + "1";
		}
		else
		{
			seg = seg + "0";
		}
		if (m_PostTrace == "")
		{
			m_PostTrace = seg;
		}
		else
		{
			m_PostTrace = m_PostTrace + "," + seg;
		}
		if (ownPresent && waited < DSBX_QA_DEL_WAIT_K)
		{
			// El indice espacial aun retiene el objeto: esperar otro frame.
			m_Probe.KeepExtJob();
			return;
		}
		DSBX_QA_Result res = m_PostRes;
		m_PostPending = false;
		m_PostOp = null;
		m_PostRes = null;
		PutNum(res.read, "post_count_n", postObjs.Count());
		PutNum(res.read, "post_frame_n", m_Probe.m_Frame);
		PutNum(res.read, "diag_del_wait_n", m_PostWaitN);
		PutStr(res.read, "diag_del_trace_s", m_PostTrace);
		FillCensus(res.read, postObjs, "post");
		res.status = "done";
		res.reason = "";
		res.done_ms = m_Probe.NowMs();
		res.frame_done = m_Probe.m_Frame;
		m_Probe.FinishExtJob(res);
		m_PostOwnObj = null;
		m_PostTrace = "";
		m_PostWaitN = 0;
	}

	override void OnJobEnd(string job_id, string state, string reason)
	{
	}

	override void OnRpc(PlayerIdentity sender, Object target, int rpc_type, ParamsReadContext ctx)
	{
	}

	override void OnShutdown()
	{
		m_PostPending = false;
		m_PostOp = null;
		m_PostRes = null;
		m_PostOwnObj = null;
		m_PostTrace = "";
		m_PostWaitN = 0;
		WipeLive();
	}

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

	string Clip32(string s)
	{
		if (s.Length() <= 32)
		{
			return s;
		}
		return s.Substring(0, 32);
	}

	void PutStr(DSBX_QA_Read read, string k, string v)
	{
		read.sk.Insert(k);
		read.sv.Insert(Clip32(v));
	}

	void PutNum(DSBX_QA_Read read, string k, float v)
	{
		read.nk.Insert(k);
		read.nv.Insert(v);
	}

	void MarkPayload(DSBX_QA_Read read)
	{
		read.has.Insert("payload");
	}

	float SeaB(float y)
	{
		if (y <= DSBX_QA_SEA_CLASS_M)
		{
			return 1.0;
		}
		return 0.0;
	}

	int FindLive(Object obj)
	{
		int i = 0;
		while (i < m_LiveObjs.Count())
		{
			if (m_LiveObjs.Get(i) == obj)
			{
				return i;
			}
			i = i + 1;
		}
		return -1;
	}

	int CensusRef(Object obj)
	{
		int i = 0;
		while (i < m_SeenObjs.Count())
		{
			if (m_SeenObjs.Get(i) == obj)
			{
				return m_SeenRefs.Get(i);
			}
			i = i + 1;
		}
		int r = m_NextRefN;
		m_NextRefN = m_NextRefN + 1;
		m_SeenObjs.Insert(obj);
		m_SeenRefs.Insert(r);
		return r;
	}

	int TrackLive(Object obj)
	{
		int r = CensusRef(obj);
		if (FindLive(obj) < 0)
		{
			m_LiveObjs.Insert(obj);
			m_LiveRefs.Insert(r);
		}
		return r;
	}

	void DropLiveAt(int idx)
	{
		m_LiveObjs.RemoveOrdered(idx);
		m_LiveRefs.RemoveOrdered(idx);
	}

	void WipeLive()
	{
		int i = m_LiveObjs.Count() - 1;
		while (i >= 0)
		{
			Object obj = m_LiveObjs.Get(i);
			if (obj)
			{
				g_Game.ObjectDelete(obj);
			}
			DropLiveAt(i);
			i = i - 1;
		}
	}

	Object SpawnTrackedObject(string class_name, vector pos, int flags, out int ent_id, out string obs_class, out vector obs_pos, out vector bbox_min, out vector bbox_max)
	{
		ent_id = 0;
		obs_class = "";
		obs_pos = Vector(0, 0, 0);
		bbox_min = Vector(0, 0, 0);
		bbox_max = Vector(0, 0, 0);
		Object obj = g_Game.CreateObjectEx(class_name, pos, flags);
		if (!obj)
		{
			return null;
		}
		m_SpawnSeqN = m_SpawnSeqN + 1;
		ent_id = obj.GetID();
		g_Game.ObjectGetType(obj, obs_class);
		obs_pos = obj.GetPosition();
		vector box[2];
		obj.ClippingInfo(box);
		bbox_min = box[0];
		bbox_max = box[1];
		TrackLive(obj);
		return obj;
	}

	void FillCensus(DSBX_QA_Read read, array<Object> objs, string phase)
	{
		int i = 0;
		while (i < objs.Count())
		{
			Object obj = objs.Get(i);
			int idn = 0;
			int refn = 0;
			if (obj)
			{
				idn = obj.GetID();
				if (idn < 0)
				{
					idn = 0;
				}
				refn = CensusRef(obj);
			}
			read.ncell.Insert(idn);
			read.ncell.Insert(refn);
			read.scell.Insert(phase);
			read.rows = read.rows + 1;
			i = i + 1;
		}
	}

	void DoWorldRead(DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string modeId;
		float x0;
		float z0;
		float stepM;
		float rowN;
		float chunkN;
		if (!GetStr(args, "mode_id", modeId) || !GetNum(args, "x0_m", x0) || !GetNum(args, "z0_m", z0) || !GetNum(args, "step_m", stepM) || !GetNum(args, "row_n", rowN) || !GetNum(args, "chunk_n", chunkN))
		{
			res.status = "rejected";
			res.reason = "bad_args";
			return;
		}
		if ((modeId != "grid_row" && modeId != "patch_row") || stepM <= 0.0 || rowN < 0.0 || chunkN < 1.0 || chunkN > 8.0)
		{
			res.status = "rejected";
			res.reason = "bad_args";
			return;
		}
		World world = g_Game.GetWorld();
		if (!world)
		{
			res.status = "error";
			res.reason = "world_unavailable";
			return;
		}
		float worldSize = world.GetWorldSize();
		float seaLevel = g_Game.SurfaceGetSeaLevel();
		int n = (int)chunkN;
		int c = 0;
		MarkPayload(res.read);
		PutStr(res.read, "world_name", g_Game.GetWorldName());
		PutStr(res.read, "mode_id", modeId);
		PutNum(res.read, "world_size_m", worldSize);
		PutNum(res.read, "sea_level_m", seaLevel);
		PutNum(res.read, "x0_m", x0);
		PutNum(res.read, "z0_m", z0);
		PutNum(res.read, "step_m", stepM);
		PutNum(res.read, "row_n", rowN);
		PutNum(res.read, "tick_ms", g_Game.GetTime());
		PutNum(res.read, "frame", m_Probe.m_Frame);
		res.read.ncol.Insert("y_m");
		res.read.ncol.Insert("sea_b");
		while (c < n)
		{
			float x = x0 + ((float)c) * stepM;
			float y = g_Game.SurfaceY(x, z0);
			float sb = SeaB(y);
			res.read.ncell.Insert(y);
			res.read.ncell.Insert(sb);
			res.read.rows = res.read.rows + 1;
			c = c + 1;
		}
		res.status = "done";
		res.reason = "";
	}

	void SampleCell(float xmin, float zmax, int r, int c, out float sx, out float sz, out float y, out float sb)
	{
		sx = xmin + 3.75 * ((float)c);
		sz = zmax - 3.75 * ((float)r);
		y = g_Game.SurfaceY(sx, sz);
		sb = SeaB(y);
	}

	void DoFeatureLocate(DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string pointId;
		string featureKind;
		string modeId;
		float xmin;
		float zmin;
		float xmax;
		float zmax;
		if (!GetStr(args, "point_id", pointId) || !GetStr(args, "feature_kind", featureKind) || !GetStr(args, "mode_id", modeId))
		{
			res.status = "rejected";
			res.reason = "bad_args";
			return;
		}
		if ((featureKind != "relief_peak" && featureKind != "coast_ns" && featureKind != "coast_ew") || (modeId != "calibrate" && modeId != "verify"))
		{
			res.status = "rejected";
			res.reason = "bad_args";
			return;
		}
		if (!GetNum(args, "x_min_m", xmin) || !GetNum(args, "z_min_m", zmin) || !GetNum(args, "x_max_m", xmax) || !GetNum(args, "z_max_m", zmax) || xmax <= xmin || zmax <= zmin)
		{
			res.status = "rejected";
			res.reason = "bad_args";
			return;
		}
		float reqX = 0.0;
		float reqZ = 0.0;
		bool hasReqX = GetNum(args, "req_x_m", reqX);
		bool hasReqZ = GetNum(args, "req_z_m", reqZ);
		if (modeId == "calibrate" && (hasReqX || hasReqZ))
		{
			res.status = "rejected";
			res.reason = "bad_args";
			return;
		}
		if (modeId == "verify" && (!hasReqX || !hasReqZ))
		{
			res.status = "rejected";
			res.reason = "bad_args";
			return;
		}
		World world = g_Game.GetWorld();
		if (!world)
		{
			res.status = "error";
			res.reason = "world_unavailable";
			return;
		}
		float worldSize = world.GetWorldSize();
		float ygrid[256];
		float sgrid[256];
		int r = 0;
		int c = 0;
		while (r < 16)
		{
			c = 0;
			while (c < 16)
			{
				float sx;
				float sz;
				float y;
				float sb;
				SampleCell(xmin, zmax, r, c, sx, sz, y, sb);
				ygrid[r * 16 + c] = y;
				sgrid[r * 16 + c] = sb;
				c = c + 1;
			}
			r = r + 1;
		}
		float srvX = 0.0;
		float srvY = 0.0;
		float srvZ = 0.0;
		float prom = 0.0;
		float found = 0.0;
		float a0x = 0.0;
		float a0z = 0.0;
		float a0y = 0.0;
		float a0s = 0.0;
		float a1x = 0.0;
		float a1z = 0.0;
		float a1y = 0.0;
		float a1s = 0.0;
		if (featureKind == "relief_peak")
		{
			float ymax = -1000000.0;
			float yborder = -1000000.0;
			int anySea = 0;
			r = 0;
			while (r < 16)
			{
				c = 0;
				while (c < 16)
				{
					if (sgrid[r * 16 + c] != 0.0)
					{
						anySea = 1;
					}
					float yy = ygrid[r * 16 + c];
					if (yy > ymax)
					{
						ymax = yy;
					}
					if ((r == 0 || r == 15 || c == 0 || c == 15) && yy > yborder)
					{
						yborder = yy;
					}
					c = c + 1;
				}
				r = r + 1;
			}
			prom = ymax - yborder;
			int mcount = 0;
			float sumc = 0.0;
			float sumr = 0.0;
			if (anySea == 0 && prom >= 5.0)
			{
				r = 1;
				while (r < 15)
				{
					c = 1;
					while (c < 15)
					{
						if (ygrid[r * 16 + c] >= ymax - 0.5)
						{
							mcount = mcount + 1;
							sumc = sumc + ((float)c);
							sumr = sumr + ((float)r);
						}
						c = c + 1;
					}
					r = r + 1;
				}
			}
			if (mcount >= 1 && mcount <= 9)
			{
				found = 1.0;
				srvX = xmin + 3.75 * (sumc / ((float)mcount));
				srvZ = zmax - 3.75 * (sumr / ((float)mcount));
				srvY = ymax;
				float bmax = -1000000.0;
				int br = 0;
				int bc = 0;
				r = 0;
				while (r < 16)
				{
					c = 0;
					while (c < 16)
					{
						if ((r == 0 || r == 15 || c == 0 || c == 15) && ygrid[r * 16 + c] > bmax)
						{
							bmax = ygrid[r * 16 + c];
							br = r;
							bc = c;
						}
						c = c + 1;
					}
					r = r + 1;
				}
				SampleCell(xmin, zmax, br, bc, a0x, a0z, a0y, a0s);
				float imax = -1000000.0;
				int ir = 1;
				int ic = 1;
				r = 1;
				while (r < 15)
				{
					c = 1;
					while (c < 15)
					{
						if (ygrid[r * 16 + c] > imax)
						{
							imax = ygrid[r * 16 + c];
							ir = r;
							ic = c;
						}
						c = c + 1;
					}
					r = r + 1;
				}
				SampleCell(xmin, zmax, ir, ic, a1x, a1z, a1y, a1s);
			}
		}
		else
		{
			int kstar = -1;
			int ncand = 0;
			int k = 3;
			while (k <= 13)
			{
				int okLand = 1;
				int t = 0;
				while (t < k)
				{
					float seaT;
					if (featureKind == "coast_ns")
					{
						seaT = sgrid[t * 16 + 8];
					}
					else
					{
						seaT = sgrid[8 * 16 + t];
					}
					if (seaT != 0.0)
					{
						okLand = 0;
					}
					t = t + 1;
				}
				int okSea = 1;
				t = k;
				while (t < 16)
				{
					float seaU;
					if (featureKind == "coast_ns")
					{
						seaU = sgrid[t * 16 + 8];
					}
					else
					{
						seaU = sgrid[8 * 16 + t];
					}
					if (seaU != 1.0)
					{
						okSea = 0;
					}
					t = t + 1;
				}
				if (okLand == 1 && okSea == 1)
				{
					ncand = ncand + 1;
					kstar = k;
				}
				k = k + 1;
			}
			if (ncand == 1)
			{
				float yland;
				if (featureKind == "coast_ns")
				{
					yland = ygrid[(kstar - 1) * 16 + 8];
				}
				else
				{
					yland = ygrid[8 * 16 + (kstar - 1)];
				}
				prom = yland - DSBX_QA_SEA_CLASS_M;
				if (prom >= 0.20)
				{
					found = 1.0;
					srvY = yland;
					if (featureKind == "coast_ns")
					{
						srvX = xmin + 30.0;
						srvZ = zmax - (((float)kstar) - 0.5) * 3.75;
						SampleCell(xmin, zmax, kstar - 1, 8, a0x, a0z, a0y, a0s);
						SampleCell(xmin, zmax, kstar, 8, a1x, a1z, a1y, a1s);
					}
					else
					{
						srvX = xmin + (((float)kstar) - 0.5) * 3.75;
						srvZ = zmax - 30.0;
						SampleCell(xmin, zmax, 8, kstar - 1, a0x, a0z, a0y, a0s);
						SampleCell(xmin, zmax, 8, kstar, a1x, a1z, a1y, a1s);
					}
				}
			}
		}
		string decision = "rejected";
		string reason = "feature_not_found";
		float errXz = 0.0;
		float errRefl = 0.0;
		if (modeId == "calibrate")
		{
			reqX = 0.0;
			reqZ = 0.0;
			if (found == 1.0)
			{
				decision = "located";
				reason = "";
			}
		}
		else
		{
			errXz = Math.Sqrt((reqX - srvX) * (reqX - srvX) + (reqZ - srvZ) * (reqZ - srvZ));
			errRefl = Math.AbsFloat((worldSize - reqZ) - srvZ);
			if (reqX < 0.0 || reqX > worldSize || reqZ < 0.0 || reqZ > worldSize)
			{
				decision = "rejected";
				reason = "out_of_map";
			}
			else if (found == 0.0)
			{
				decision = "rejected";
				reason = "feature_not_found";
			}
			else if (errXz >= 10.0 && errRefl < 50.0 && Math.AbsFloat(reqX - srvX) < 50.0)
			{
				decision = "rejected";
				reason = "inverted_axis";
			}
			else if (errXz >= 10.0)
			{
				decision = "rejected";
				reason = "verification_error_exceeded";
			}
			else
			{
				decision = "verified";
				reason = "";
			}
		}
		MarkPayload(res.read);
		PutStr(res.read, "point_id", pointId);
		PutStr(res.read, "mode_id", modeId);
		PutStr(res.read, "decision_id", decision);
		PutStr(res.read, "reject_reason_id", reason);
		PutNum(res.read, "req_x_m", reqX);
		PutNum(res.read, "req_z_m", reqZ);
		PutNum(res.read, "srv_feature_found_b", found);
		PutNum(res.read, "srv_x_m", srvX);
		PutNum(res.read, "srv_y_m", srvY);
		PutNum(res.read, "srv_z_m", srvZ);
		PutNum(res.read, "prominence_m", prom);
		PutNum(res.read, "err_xz_m", errXz);
		PutNum(res.read, "err_reflected_z_m", errRefl);
		PutNum(res.read, "tick_ms", g_Game.GetTime());
		PutNum(res.read, "frame", m_Probe.m_Frame);
		res.read.ncol.Insert("sx_m");
		res.read.ncol.Insert("sz_m");
		res.read.ncol.Insert("y_m");
		res.read.ncol.Insert("sea_b");
		res.read.ncell.Insert(a0x);
		res.read.ncell.Insert(a0z);
		res.read.ncell.Insert(a0y);
		res.read.ncell.Insert(a0s);
		res.read.ncell.Insert(a1x);
		res.read.ncell.Insert(a1z);
		res.read.ncell.Insert(a1y);
		res.read.ncell.Insert(a1s);
		res.read.rows = 2;
		res.status = "done";
		res.reason = "";
	}

	void ProbeRay(float x, float z, float terrainY, out float rayHitB, out float hitY, out string hitClass)
	{
		rayHitB = 0.0;
		hitY = 0.0;
		hitClass = "";
		vector from = Vector(x, terrainY + 100.0, z);
		vector to = Vector(x, terrainY + 0.25, z);
		RaycastRVParams rvParams = new RaycastRVParams(from, to, null, 0.0);
		rvParams.type = ObjIntersect.View;
		array<ref RaycastRVResult> results = new array<ref RaycastRVResult>();
		bool okRv = DayZPhysics.RaycastRVProxy(rvParams, results);
		if (okRv && results.Count() > 0)
		{
			RaycastRVResult best = results.Get(0);
			int i = 1;
			float bestD = vector.DistanceSq(from, best.pos);
			while (i < results.Count())
			{
				RaycastRVResult cur = results.Get(i);
				float d = vector.DistanceSq(from, cur.pos);
				if (d < bestD)
				{
					bestD = d;
					best = cur;
				}
				i = i + 1;
			}
			if (best && best.obj)
			{
				rayHitB = 1.0;
				hitY = best.pos[1];
				g_Game.ObjectGetType(best.obj, hitClass);
			}
		}
		Object hitObj;
		vector hitPos;
		vector hitN;
		float hitF;
		PhxInteractionLayers mask = PhxInteractionLayers.BUILDING | PhxInteractionLayers.ROADWAY;
		bool okB = DayZPhysics.RayCastBullet(from, to, mask, null, hitObj, hitPos, hitN, hitF);
		if (okB && hitObj)
		{
			if (rayHitB == 0.0 || hitPos[1] > hitY)
			{
				rayHitB = 1.0;
				hitY = hitPos[1];
				g_Game.ObjectGetType(hitObj, hitClass);
			}
		}
	}

	void DoPlaceGround(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		string pointId;
		string classId;
		float reqX;
		float reqZ;
		if (!GetStr(args, "point_id", pointId) || !GetStr(args, "class_id", classId) || !GetNum(args, "req_x_m", reqX) || !GetNum(args, "req_z_m", reqZ))
		{
			res.status = "rejected";
			res.reason = "bad_args";
			return;
		}
		World world = g_Game.GetWorld();
		if (!world)
		{
			res.status = "error";
			res.reason = "world_unavailable";
			return;
		}
		float worldSize = world.GetWorldSize();
		int seqPre = m_SpawnSeqN;
		string decision = "rejected";
		string reason = "";
		string hitClass = "";
		string obsClass = "";
		float terrainY = 0.0;
		float roadY = 0.0;
		float rayHitB = 0.0;
		float hitY = 0.0;
		int entId = 0;
		vector obsPos = Vector(0, 0, 0);
		vector bboxMin = Vector(0, 0, 0);
		vector bboxMax = Vector(0, 0, 0);
		float obsSurfY = 0.0;
		int preCount = 0;
		int postCount = 0;
		int ownRef = 0;
		int delFrame = 0;
		int postFrame = 0;
		array<Object> preObjs = new array<Object>();
		array<CargoBase> preCargo = new array<CargoBase>();
		array<Object> postObjs = new array<Object>();
		array<CargoBase> postCargo = new array<CargoBase>();
		bool outMap = reqX < 0.0 || reqX > worldSize || reqZ < 0.0 || reqZ > worldSize;
		if (!outMap)
		{
			terrainY = g_Game.SurfaceY(reqX, reqZ);
			roadY = g_Game.SurfaceRoadY(reqX, reqZ);
			ProbeRay(reqX, reqZ, terrainY, rayHitB, hitY, hitClass);
		}
		string fault = "";
		if (m_Probe)
		{
			fault = m_Probe.GetOpFault();
		}
		bool elevated = false;
		if (!outMap)
		{
			if (roadY - terrainY > 0.25)
			{
				elevated = true;
			}
			if (rayHitB == 1.0 && hitY > terrainY + 0.25)
			{
				elevated = true;
			}
		}
		bool doSpawn = false;
		if (outMap)
		{
			reason = "out_of_map";
		}
		else if (elevated && fault != "ignore_elevated_surface")
		{
			reason = "elevated_surface";
			if (fault == "spawn_then_reject")
			{
				doSpawn = true;
			}
		}
		else
		{
			doSpawn = true;
		}
		vector censusPos = Vector(reqX, terrainY, reqZ);
		g_Game.GetObjectsAtPosition(censusPos, 2.0, preObjs, preCargo);
		preCount = preObjs.Count();
		Object spawned = null;
		if (doSpawn)
		{
			if (!m_Probe.LeaseOk())
			{
				WipeLive();
				res.status = "error";
				res.reason = "lease_expired";
				return;
			}
			int flags = ECE_NOLIFETIME | ECE_NOPERSISTENCY_WORLD | ECE_PLACE_ON_SURFACE;
			vector spawnPos = Vector(reqX, terrainY, reqZ);
			spawned = SpawnTrackedObject(classId, spawnPos, flags, entId, obsClass, obsPos, bboxMin, bboxMax);
			if (spawned)
			{
				ownRef = TrackLive(spawned);
				vector placed = Vector(reqX, terrainY - bboxMin[1], reqZ);
				spawned.SetPosition(placed);
				obsPos = spawned.GetPosition();
				vector box2[2];
				spawned.ClippingInfo(box2);
				bboxMin = box2[0];
				bboxMax = box2[1];
				obsSurfY = g_Game.SurfaceY(obsPos[0], obsPos[2]);
				g_Game.ObjectGetType(spawned, obsClass);
			}
			else
			{
				reason = "spawn_failed";
				doSpawn = false;
			}
		}
		Object ownDeleted = null;
		if (spawned && reason == "elevated_surface")
		{
			int idxDel = FindLive(spawned);
			ownDeleted = spawned;
			g_Game.ObjectDelete(spawned);
			delFrame = m_Probe.m_Frame;
			if (idxDel >= 0)
			{
				DropLiveAt(idxDel);
			}
			spawned = null;
		}
		else if (spawned && reason == "")
		{
			int idxOk = FindLive(spawned);
			ownDeleted = spawned;
			g_Game.ObjectDelete(spawned);
			delFrame = m_Probe.m_Frame;
			if (idxOk >= 0)
			{
				DropLiveAt(idxOk);
			}
			spawned = null;
			decision = "placed";
		}
		WipeLive();
		MarkPayload(res.read);
		PutStr(res.read, "point_id", pointId);
		PutStr(res.read, "decision_id", decision);
		PutStr(res.read, "reject_reason_id", reason);
		PutStr(res.read, "hit_class_id", hitClass);
		PutStr(res.read, "obs_class_id", obsClass);
		PutNum(res.read, "req_x_m", reqX);
		PutNum(res.read, "req_z_m", reqZ);
		PutNum(res.read, "terrain_y_m", terrainY);
		PutNum(res.read, "road_y_m", roadY);
		PutNum(res.read, "ray_hit_b", rayHitB);
		PutNum(res.read, "hit_y_m", hitY);
		PutNum(res.read, "seq_pre_n", seqPre);
		PutNum(res.read, "seq_post_n", m_SpawnSeqN);
		PutNum(res.read, "ent_id_n", entId);
		PutNum(res.read, "obs_x_m", obsPos[0]);
		PutNum(res.read, "obs_y_m", obsPos[1]);
		PutNum(res.read, "obs_z_m", obsPos[2]);
		PutNum(res.read, "bbox_min_y_m", bboxMin[1]);
		PutNum(res.read, "bbox_max_y_m", bboxMax[1]);
		PutNum(res.read, "obs_surf_y_m", obsSurfY);
		PutNum(res.read, "pre_count_n", preCount);
		PutNum(res.read, "tick_ms", g_Game.GetTime());
		PutNum(res.read, "frame", m_Probe.m_Frame);
		PutNum(res.read, "own_ref_n", ownRef);
		PutNum(res.read, "delete_frame_n", delFrame);
		PutNum(res.read, "census_ids_b", m_CensusIdsB);
		res.read.ncol.Insert("id_n");
		res.read.ncol.Insert("ref_n");
		res.read.scol.Insert("phase_s");
		FillCensus(res.read, preObjs, "pre");
		if (delFrame > 0)
		{
			// Creo y borro en este frame: el censo posterior solo es honesto en
			// el frame siguiente, cuando el motor ya aplico el borrado.
			m_PostPending = true;
			m_PostOp = op;
			m_PostRes = res;
			m_PostCensusPos = censusPos;
			m_PostDelFrame = delFrame;
			m_PostWaitN = 0;
			m_PostOwnObj = ownDeleted;
			m_PostTrace = "";
			m_Probe.BeginExtJob(op, args, res.recv_ms, res.frame_recv);
			return;
		}
		postFrame = m_Probe.m_Frame;
		g_Game.GetObjectsAtPosition(censusPos, 2.0, postObjs, postCargo);
		postCount = postObjs.Count();
		PutNum(res.read, "post_count_n", postCount);
		PutNum(res.read, "post_frame_n", postFrame);
		FillCensus(res.read, postObjs, "post");
		res.status = "done";
		res.reason = "";
	}
}
