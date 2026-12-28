// F3-offline-2 §7: despacho de actor.apply, actor.reset y actor.observe al motor registrado.
// Convención de la interfaz: "" es éxito; cualquier otra cadena es el código de fallo.
// State devuelve la fila §2.1 serializada (empieza por "[") o un código de fallo.
// El camino con motor disponible es [verify] hasta que haya adaptador: con el motor base
// todo verbo de actor se rechaza con expansion_unavailable.
class DSBX_ActorOps : Managed
{
	ref array<string> m_Lids;
	ref map<string, string> m_LidDoc;
	ref map<string, int> m_LidRev;
	ref map<string, string> m_LidHash;
	ref map<string, vector> m_LidPos;
	// Foto de actor.observe: se toma entera al pedir la primera página, para que todas sean del mismo tick.
	ref array<string> m_PhotoRows;
	ref array<string> m_PhotoEvents;

	void DSBX_ActorOps()
	{
		m_Lids = new array<string>();
		m_LidDoc = new map<string, string>();
		m_LidRev = new map<string, int>();
		m_LidHash = new map<string, string>();
		m_LidPos = new map<string, vector>();
		m_PhotoRows = new array<string>();
		m_PhotoEvents = new array<string>();
	}

	void GetLidsForGeneration(string docId, int rev, string hash, array<string> outLids)
	{
		if (!outLids)
		{
			return;
		}
		outLids.Clear();
		if (!m_Lids || !m_LidDoc || !m_LidRev || !m_LidHash)
		{
			return;
		}
		int i = 0;
		while (i < m_Lids.Count())
		{
			string lid = m_Lids.Get(i);
			if (m_LidRev.Contains(lid) && m_LidHash.Contains(lid))
			{
				string recDoc = "";
				if (m_LidDoc.Contains(lid))
				{
					recDoc = m_LidDoc.Get(lid);
				}
				int recRev = m_LidRev.Get(lid);
				string recHash = m_LidHash.Get(lid);
				bool docOk = (docId == "" || recDoc == docId);
				if (docOk && recRev == rev && recHash == hash)
				{
					outLids.Insert(lid);
				}
			}
			i = i + 1;
		}
	}

	void StartOrder(DSBX_Peer peer, DSBX_CacheEntry entry)
	{
		if (!peer || !entry || !entry.m_Order)
		{
			return;
		}
		DSBX_ActorEngine engine = DSBX_ActorEngineRegistry.Get();
		if (!engine.IsAvailable())
		{
			peer.FinishEntry(entry, "rejected", "expansion_unavailable", "{}");
			return;
		}
		string verb = entry.m_Order.verb;
		DSBX_Args args = entry.m_Order.args;
		if (verb == "actor.apply")
		{
			Apply(peer, entry, engine, args);
			return;
		}
		if (verb == "actor.reset")
		{
			Reset(peer, entry, engine);
			return;
		}
		if (verb == "actor.observe")
		{
			if (args.pg == 1)
			{
				TakePhoto(engine);
			}
			string pageBody = PhotoPageJson(args.pg);
			if (pageBody == "")
			{
				peer.FinishEntry(entry, "rejected", "bad_args", "{}");
				return;
			}
			peer.FinishEntry(entry, "done", "", pageBody);
			return;
		}
		peer.FinishEntry(entry, "rejected", "unknown_verb", "{}");
	}

	protected void Apply(DSBX_Peer peer, DSBX_CacheEntry entry, DSBX_ActorEngine engine, DSBX_Args args)
	{
		if (!args.a_items || !args.mk_x_mm || !args.mk_z_mm || !args.g_emote || !args.g_at || !args.g_t_ms)
		{
			peer.FinishEntry(entry, "rejected", "bad_args", "{}");
			return;
		}
		if (args.mk_x_mm.Count() != args.mk_z_mm.Count() || args.g_emote.Count() != args.g_at.Count() || args.g_emote.Count() != args.g_t_ms.Count())
		{
			peer.FinishEntry(entry, "rejected", "bad_args", "{}");
			return;
		}
		vector pos = Vector(args.a_x_mm / 1000.0, 0, args.a_z_mm / 1000.0);
		float yaw = args.a_yaw_mdeg / 1000.0;
		string res = engine.Spawn(args.a_lid, args.a_cls, pos, yaw, args.a_items);
		if (res != "")
		{
			peer.FinishEntry(entry, "error", res, "{}");
			return;
		}
		if (m_Lids.Find(args.a_lid) < 0)
		{
			m_Lids.Insert(args.a_lid);
		}
		m_LidDoc.Set(args.a_lid, args.doc_id);
		m_LidRev.Set(args.a_lid, args.rev);
		m_LidHash.Set(args.a_lid, args.hash);
		m_LidPos.Set(args.a_lid, pos);
		array<vector> marks = new array<vector>();
		for (int k = 0; k < args.mk_x_mm.Count(); k++)
		{
			marks.Insert(Vector(args.mk_x_mm[k] / 1000.0, 0, args.mk_z_mm[k] / 1000.0));
		}
		res = engine.SetMarks(args.a_lid, marks, args.a_behaviour, args.a_roam_mm / 1000.0);
		if (res != "")
		{
			peer.FinishEntry(entry, "error", res, "{}");
			return;
		}
		for (int gi = 0; gi < args.g_emote.Count(); gi++)
		{
			res = engine.RequestGesture(args.a_lid, gi, args.g_emote[gi], args.g_at[gi], args.g_t_ms[gi]);
			if (res != "")
			{
				peer.FinishEntry(entry, "error", res, "{}");
				return;
			}
		}
		string body = ReadJson(engine, args.a_lid);
		peer.FinishEntry(entry, "done", "", body);
	}

	protected void Reset(DSBX_Peer peer, DSBX_CacheEntry entry, DSBX_ActorEngine engine)
	{
		array<string> kept = new array<string>();
		foreach (string lid : m_Lids)
		{
			string res = engine.Despawn(lid);
			if (res != "")
			{
				kept.Insert(lid);
			}
			else
			{
				m_LidDoc.Remove(lid);
				m_LidRev.Remove(lid);
				m_LidHash.Remove(lid);
				m_LidPos.Remove(lid);
			}
		}
		m_Lids = kept;
		string body = ReadJson(engine, "");
		peer.FinishEntry(entry, "done", "", body);
	}

	protected void TakePhoto(DSBX_ActorEngine engine)
	{
		m_PhotoRows.Clear();
		m_PhotoEvents.Clear();
		foreach (string lid : m_Lids)
		{
			string row = engine.State(lid);
			if (row.Length() == 0 || row.Get(0) != "[")
			{
				continue;
			}
			m_PhotoRows.Insert(row);
			string rest = engine.Gestures(lid);
			// Los eventos son listas planas: "],[" solo aparece entre uno y el siguiente.
			while (rest != "")
			{
				int cut = rest.IndexOf("],[");
				if (cut < 0)
				{
					m_PhotoEvents.Insert(rest);
					break;
				}
				string one = rest.Substring(0, cut + 1);
				m_PhotoEvents.Insert(one);
				int from = cut + 2;
				rest = rest.Substring(from, rest.Length() - from);
			}
		}
	}

	// Página de la foto: las piezas (primero filas, después eventos) desde el cursor hasta llenar el mensaje.
	// `next` es el cursor de la siguiente, o 0 en la última. "" si el cursor no vale.
	protected string PhotoPageJson(int cursor)
	{
		int rowsN = m_PhotoRows.Count();
		int total = rowsN + m_PhotoEvents.Count();
		if (cursor < 1 || cursor > total + 1)
		{
			return "";
		}
		string rows = "";
		string events = "";
		int used = 0;
		int i = cursor - 1;
		while (i < total)
		{
			string piece;
			if (i < rowsN)
			{
				piece = m_PhotoRows.Get(i);
			}
			else
			{
				piece = m_PhotoEvents.Get(i - rowsN);
			}
			if (used > 0 && used + piece.Length() + 1 > DSBX_Const.PAGE_BYTES)
			{
				break;
			}
			used = used + piece.Length() + 1;
			if (i < rowsN)
			{
				if (rows != "")
				{
					rows = rows + ",";
				}
				rows = rows + piece;
			}
			else
			{
				if (events != "")
				{
					events = events + ",";
				}
				events = events + piece;
			}
			i = i + 1;
		}
		int next = 0;
		if (i < total)
		{
			next = i + 1;
		}
		return "{\"actors\":[" + rows + "],\"gestures\":[" + events + "],\"next\":" + next.ToString() + "}";
	}

	// Foto §2.3 de la parte 1: filas de los actores vivos y eventos de gesto de esas filas.
	// Con `only`, solo esa fila y sus eventos.
	protected string ReadJson(DSBX_ActorEngine engine, string only)
	{
		string rows = "";
		string events = "";
		foreach (string lid : m_Lids)
		{
			if (only != "" && lid != only)
			{
				continue;
			}
			string row = engine.State(lid);
			if (row.Length() == 0 || row.Get(0) != "[")
			{
				continue;
			}
			if (rows != "")
			{
				rows = rows + ",";
			}
			rows = rows + row;
			string ev = engine.Gestures(lid);
			if (ev != "")
			{
				if (events != "")
				{
					events = events + ",";
				}
				events = events + ev;
			}
		}
		return "{\"actors\":[" + rows + "],\"gestures\":[" + events + "]}";
	}
}
