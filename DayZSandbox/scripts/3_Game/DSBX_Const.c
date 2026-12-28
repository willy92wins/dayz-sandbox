const int DSBX_WIRE_CAP = 3500;
const int DSBX_RPC_EPOCH = 26111501;
const int DSBX_RPC_EPOCH_REQ = 26111502;
const int DSBX_RPC_TAKE_READY = 26111511;
const int DSBX_RPC_TAKE_GO = 26111512;
const int DSBX_RPC_TAKE_CAM_ACK = 26111513;
const int DSBX_RPC_TAKE_STOP_KEY = 26111514;
const int DSBX_RPC_TAKE_STOP_ACK = 26111515;
const int DSBX_RPC_TAKE_END = 26111516;

class DSBX_Const
{
	const int ST_SIN_CONFIG = 0;
	const int ST_HELLO = 1;
	const int ST_LISTO = 2;

	const int CH_P = 1;
	const int CH_R = 2;

	const int KIND_HELLO = 1;
	const int KIND_POLL = 2;
	const int KIND_KEEPALIVE = 3;
	const int KIND_RESULT = 4;
	const int KIND_CATALOG = 5;

	const int CACHE_EN_CURSO = 1;
	const int CACHE_TERMINADA = 2;

	const int DEFAULT_LEASE_MS = 3000;
	const int DEFAULT_HOLD_MS = 2000;
	const int DEFAULT_RETRY_MS = 2000;
	const int KEEPALIVE_MS = 500;
	const int DEADLINE_MARGIN_MS = 100;
	const int RETENTION_EXTRA_MS = 1000;
	const int CACHE_CAP = 1024;
	// Contenido de una página de actores; el resto de DSBX_WIRE_CAP queda para el sobre del resultado.
	const int PAGE_BYTES = 3000;
	const int SKEW_PAGE_ACTORS = 16;
	const int BASE_BACKOFF_MS = 250;
	const int WATCHDOG_MS = 6000;
	const int EPOCH_REQ_MS = 2000;
	const int CALLBACK_POOL_MAX = 4;
	const int CALLBACK_BUDGET = 2000;
	// A callback retired after a failure is reused once this long has passed (the engine may repeat
	// OnError for the same request only while it is being processed). Without reuse, a backend that is
	// down would spend the budget in about 67 minutes (Enforce review, 15-nov).
	const int CALLBACK_QUARANTINE_MS = 60000;
	// With the backend down, P fails about once per DEFAULT_RETRY_MS, so one quarantine period holds about
	// 30 callbacks; the cap leaves twice that (Enforce review, 15-nov).
	const int CALLBACK_QUARANTINE_MAX = 64;
	// Engine state measured in game for an HTTP 4xx (a 409 arrives as 5, a 500 as 6). The script enum
	// is sequential, so EREST_ERROR_CLIENTERROR is 6 and does not match a 4xx (partida brief, H-07).
	const int REST_STATE_4XX = 5;
	const int CATALOG_SCAN_BATCH = 200;
	const int R_MAX_FAILURES = 4;

	const string MOD_VER = "0.1.0";
	const string EMPTY_REG_SHA256 = "0000000000000000000000000000000000000000000000000000000000000000";

	const float CAM_FOCUS_BLUR = 1.0;
	const int CAM_MAX_KEYS = 32;
	const int CAM_MAX_MARKS = 32;
	const float CAM_FREE_SPEED = 5.0;
	const int CAM_FREE_POW_MIN = -3;
	const int CAM_FREE_POW_MAX = 6;
	const float CAM_FOV_STEP = 2.0;
	const float CAM_FOV_MIN = 10.0;
	const float CAM_FOV_MAX = 120.0;

	const int TAKE_STOP_RETRY_MS = 250;
	const int TAKE_SKEW_WINDOW_MS = 3000;
}
