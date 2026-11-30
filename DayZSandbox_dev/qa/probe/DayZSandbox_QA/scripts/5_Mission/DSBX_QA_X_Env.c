class DSBX_QA_X_Env : DSBX_QA_Ext
{
	int m_EnvSetCount;
	float m_AppliedTimeMult;
	string m_ActiveFault;
	bool m_HasSet;
	float m_LastSetTickMs;
	int m_LastSetFrame;
	float m_LastSetDtSumMs;
	float m_DateSetTickMs;
	float m_DateOriginTickMs;
	bool m_BaseInit;
	int m_BaseY;
	int m_BaseMo;
	int m_BaseD;
	int m_BaseH;
	int m_BaseMi;
	float m_BaseMin;
	float m_ConvB;
	float m_ConvTickMs;
	float m_ConvDtSumMs;
	float m_ConvFrame;
	bool m_BlipStarted;
	bool m_BlipRestored;
	int m_RdY;
	int m_RdMo;
	int m_RdD;
	int m_RdH;
	int m_RdMi;
	float m_RdOvAct;
	float m_RdFogAct;
	float m_RdRainAct;
	float m_RdOvFor;
	float m_RdFogFor;
	float m_RdRainFor;
	float m_RdFrozenB;
	float m_RdMissionB;
	float m_BufKind;
	float m_BufTickMs;
	float m_BufFrame;
	int m_BufY;
	int m_BufMo;
	int m_BufD;
	int m_BufH;
	int m_BufMi;
	float m_BufOvAct;
	float m_BufFogAct;
	float m_BufRainAct;
	float m_BufOvFor;
	float m_BufFogFor;
	float m_BufRainFor;
	float m_BufFrozenB;
	float m_BufMissionB;
	bool m_BufValid;
	ref array<string> m_WatchNcol;
	ref array<string> m_NoScol;
	bool m_WatchActive;
	string m_WatchJobId;
	float m_WatchDurationMs;
	float m_WatchStepMs;
	float m_WatchBudgetMs;
	int m_WatchSeq;
	bool m_WatchPhase2;
	bool m_WatchTimeoutDone;
	int m_WatchEventN;
	float m_PStartTickMs;
	float m_PStartDtsumMs;
	float m_PCutFrame;
	float m_PMaxDtMs;
	float m_POvMin;
	float m_POvMax;
	float m_PFogMin;
	float m_PFogMax;
	float m_PRainMin;
	float m_PRainMax;
	float m_PFrozenMinB;
	float m_PMissionMaxB;
	float m_PWorstErr;
	float m_PWorstTickMs;
	int m_PWorstY;
	int m_PWorstMo;
	int m_PWorstD;
	int m_PWorstH;
	int m_PWorstMi;
	bool m_HasLastRow;
	float m_LastOvAct;
	float m_LastFogAct;
	float m_LastRainAct;
	float m_LastFrozenB;
	float m_LastMissionB;
	int m_LastY;
	int m_LastMo;
	int m_LastD;
	int m_LastH;
	int m_LastMi;

	void DSBX_QA_X_Env()
	{
		m_EnvSetCount = 0;
		m_AppliedTimeMult = 0.0;
		m_ActiveFault = "";
		m_HasSet = false;
		m_LastSetTickMs = -1.0;
		m_LastSetFrame = -1;
		m_LastSetDtSumMs = 0.0;
		m_DateSetTickMs = -1.0;
		m_DateOriginTickMs = 0.0;
		m_BaseInit = false;
		m_BaseY = 2026;
		m_BaseMo = 1;
		m_BaseD = 1;
		m_BaseH = 0;
		m_BaseMi = 0;
		m_BaseMin = 0.0;
		m_ConvB = 0.0;
		m_ConvTickMs = -1.0;
		m_ConvDtSumMs = -1.0;
		m_ConvFrame = -1.0;
		m_BlipStarted = false;
		m_BlipRestored = false;
		m_RdY = 2026;
		m_RdMo = 1;
		m_RdD = 1;
		m_RdH = 0;
		m_RdMi = 0;
		m_RdOvAct = 0.0;
		m_RdFogAct = 0.0;
		m_RdRainAct = 0.0;
		m_RdOvFor = 0.0;
		m_RdFogFor = 0.0;
		m_RdRainFor = 0.0;
		m_RdFrozenB = 0.0;
		m_RdMissionB = 0.0;
		m_BufKind = 0.0;
		m_BufTickMs = 0.0;
		m_BufFrame = 0.0;
		m_BufY = 2026;
		m_BufMo = 1;
		m_BufD = 1;
		m_BufH = 0;
		m_BufMi = 0;
		m_BufOvAct = 0.0;
		m_BufFogAct = 0.0;
		m_BufRainAct = 0.0;
		m_BufOvFor = 0.0;
		m_BufFogFor = 0.0;
		m_BufRainFor = 0.0;
		m_BufFrozenB = 0.0;
		m_BufMissionB = 0.0;
		m_BufValid = false;
		m_WatchNcol = new array<string>();
		m_WatchNcol.Insert("seq_n");
		m_WatchNcol.Insert("row_kind_n");
		m_WatchNcol.Insert("frame");
		m_WatchNcol.Insert("tick_ms");
		m_WatchNcol.Insert("dtsum_ms");
		m_WatchNcol.Insert("year_n");
		m_WatchNcol.Insert("month_n");
		m_WatchNcol.Insert("day_n");
		m_WatchNcol.Insert("hour_n");
		m_WatchNcol.Insert("minute_n");
		m_WatchNcol.Insert("overcast_actual");
		m_WatchNcol.Insert("fog_actual");
		m_WatchNcol.Insert("rain_actual");
		m_WatchNcol.Insert("overcast_forecast");
		m_WatchNcol.Insert("fog_forecast");
		m_WatchNcol.Insert("rain_forecast");
		m_WatchNcol.Insert("weather_frozen_b");
		m_WatchNcol.Insert("mission_weather_b");
		m_WatchNcol.Insert("slice_frames_n");
		m_WatchNcol.Insert("slice_dur_dtsum_ms");
		m_WatchNcol.Insert("slice_max_dt_ms");
		m_WatchNcol.Insert("ov_min");
		m_WatchNcol.Insert("ov_max");
		m_WatchNcol.Insert("fog_min");
		m_WatchNcol.Insert("fog_max");
		m_WatchNcol.Insert("rain_min");
		m_WatchNcol.Insert("rain_max");
		m_WatchNcol.Insert("frozen_min_b");
		m_WatchNcol.Insert("mission_max_b");
		m_WatchNcol.Insert("worst_date_tick_ms");
		m_WatchNcol.Insert("worst_year_n");
		m_WatchNcol.Insert("worst_month_n");
		m_WatchNcol.Insert("worst_day_n");
		m_WatchNcol.Insert("worst_hour_n");
		m_WatchNcol.Insert("worst_minute_n");
		m_NoScol = new array<string>();
		m_WatchActive = false;
		m_WatchJobId = "";
		m_WatchDurationMs = 0.0;
		m_WatchStepMs = 0.0;
		m_WatchBudgetMs = 1000.0;
		m_WatchSeq = 0;
		m_WatchPhase2 = false;
		m_WatchTimeoutDone = false;
		m_WatchEventN = 0;
		m_PStartTickMs = 0.0;
		m_PStartDtsumMs = 0.0;
		m_PCutFrame = 0.0;
		m_PMaxDtMs = 0.0;
		m_POvMin = 1000000000.0;
		m_POvMax = -1000000000.0;
		m_PFogMin = 1000000000.0;
		m_PFogMax = -1000000000.0;
		m_PRainMin = 1000000000.0;
		m_PRainMax = -1000000000.0;
		m_PFrozenMinB = 1.0;
		m_PMissionMaxB = 0.0;
		m_PWorstErr = -1.0;
		m_PWorstTickMs = 0.0;
		m_PWorstY = 2026;
		m_PWorstMo = 1;
		m_PWorstD = 1;
		m_PWorstH = 0;
		m_PWorstMi = 0;
		m_HasLastRow = false;
		m_LastOvAct = 0.0;
		m_LastFogAct = 0.0;
		m_LastRainAct = 0.0;
		m_LastFrozenB = 0.0;
		m_LastMissionB = 0.0;
		m_LastY = 2026;
		m_LastMo = 1;
		m_LastD = 1;
		m_LastH = 0;
		m_LastMi = 0;
	}

	override bool Handles(string verb, string role)
	{
		if (role != "server")
		{
			return false;
		}
		if (verb == "env_set" || verb == "env_read" || verb == "env_watch_start")
		{
			return true;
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

	bool HasNum(DSBX_QA_Args args, string key)
	{
		float tmp;
		return GetNum(args, key, tmp);
	}

	void Reject(DSBX_QA_Result res, string reason)
	{
		res.status = "rejected";
		res.reason = reason;
	}

	void ErrorRes(DSBX_QA_Result res, string reason)
	{
		res.status = "error";
		res.reason = reason;
	}

	float MinF(float a, float b)
	{
		if (a < b)
		{
			return a;
		}
		return b;
	}

	float MaxF(float a, float b)
	{
		if (a > b)
		{
			return a;
		}
		return b;
	}

	bool IsLeap(int y)
	{
		if (y % 400 == 0)
		{
			return true;
		}
		if (y % 100 == 0)
		{
			return false;
		}
		return y % 4 == 0;
	}

	int DaysInMonth(int y, int mo)
	{
		if (mo == 2 && IsLeap(y))
		{
			return 29;
		}
		if (mo == 2)
		{
			return 28;
		}
		if (mo == 4 || mo == 6 || mo == 9 || mo == 11)
		{
			return 30;
		}
		return 31;
	}

	int DaysFromCivil(int y, int mo, int d)
	{
		int yAdj = y;
		if (mo <= 2)
		{
			yAdj = y - 1;
		}
		int era = yAdj / 400;
		int yoe = yAdj - era * 400;
		int mp = mo - 3;
		if (mo <= 2)
		{
			mp = mo + 9;
		}
		int doy = (153 * mp + 2) / 5 + d - 1;
		int doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
		return era * 146097 + doe - 719468;
	}

	float DateMinutes(int y, int mo, int d, int h, int mi)
	{
		int days = DaysFromCivil(y, mo, d);
		return (days * 24 + h) * 60.0 + mi;
	}

	void MinutesToDate(float totalMin, out int y, out int mo, out int d, out int h, out int mi)
	{
		int total = (int)totalMin;
		int days = total / 1440;
		int rem = total - days * 1440;
		h = rem / 60;
		mi = rem - h * 60;
		int z = days + 719468;
		int era = z / 146097;
		int doe = z - era * 146097;
		int yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
		y = yoe + era * 400;
		int doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
		int mp = (5 * doy + 2) / 153;
		d = doy - (153 * mp + 2) / 5 + 1;
		mo = mp - 9;
		if (mp < 10)
		{
			mo = mp + 3;
		}
		if (mo <= 2)
		{
			y = y + 1;
		}
	}

	bool RefreshReadings()
	{
		World world = g_Game.GetWorld();
		if (!world)
		{
			return false;
		}
		Weather weather = g_Game.GetWeather();
		if (!weather)
		{
			return false;
		}
		world.GetDate(m_RdY, m_RdMo, m_RdD, m_RdH, m_RdMi);
		m_RdOvAct = weather.GetOvercast().GetActual();
		m_RdFogAct = weather.GetFog().GetActual();
		m_RdRainAct = weather.GetRain().GetActual();
		m_RdOvFor = weather.GetOvercast().GetForecast();
		m_RdFogFor = weather.GetFog().GetForecast();
		m_RdRainFor = weather.GetRain().GetForecast();
		m_RdFrozenB = 0.0;
		if (weather.GetWeatherUpdateFrozen())
		{
			m_RdFrozenB = 1.0;
		}
		m_RdMissionB = 0.0;
		if (weather.GetMissionWeather())
		{
			m_RdMissionB = 1.0;
		}
		if (!m_BaseInit)
		{
			m_BaseY = m_RdY;
			m_BaseMo = m_RdMo;
			m_BaseD = m_RdD;
			m_BaseH = m_RdH;
			m_BaseMi = m_RdMi;
			m_BaseMin = DateMinutes(m_RdY, m_RdMo, m_RdD, m_RdH, m_RdMi);
			m_DateOriginTickMs = m_Probe.NowMs();
			m_BaseInit = true;
		}
		return true;
	}

	bool PredicateHolds()
	{
		if (m_Probe.AbsF(m_RdOvAct - m_RdOvFor) > 0.01)
		{
			return false;
		}
		if (m_Probe.AbsF(m_RdFogAct - m_RdFogFor) > 0.01)
		{
			return false;
		}
		if (m_Probe.AbsF(m_RdRainAct - m_RdRainFor) > 0.01)
		{
			return false;
		}
		if (m_RdFrozenB != 1.0 || m_RdMissionB != 0.0)
		{
			return false;
		}
		return true;
	}

	float ExpectedMin(float tickMs)
	{
		return m_BaseMin + ((tickMs - m_DateOriginTickMs) / 60000.0) * m_AppliedTimeMult;
	}

	float FrameDateErr(float tickMs)
	{
		float actualMin = DateMinutes(m_RdY, m_RdMo, m_RdD, m_RdH, m_RdMi);
		return m_Probe.AbsF(actualMin - ExpectedMin(tickMs));
	}

	void FillSnapshot(DSBX_QA_Read read)
	{
		read.has.Insert("payload");
		read.nk.Insert("year_n");
		read.nk.Insert("month_n");
		read.nk.Insert("day_n");
		read.nk.Insert("hour_n");
		read.nk.Insert("minute_n");
		read.nk.Insert("applied_time_mult");
		read.nk.Insert("overcast_actual");
		read.nk.Insert("fog_actual");
		read.nk.Insert("rain_actual");
		read.nk.Insert("overcast_forecast");
		read.nk.Insert("fog_forecast");
		read.nk.Insert("rain_forecast");
		read.nk.Insert("weather_frozen_b");
		read.nk.Insert("mission_weather_b");
		read.nk.Insert("env_set_count_n");
		read.nk.Insert("tick_ms");
		read.nk.Insert("dtsum_ms");
		read.nk.Insert("frame");
		read.nk.Insert("set_tick_ms");
		read.nk.Insert("date_set_tick_ms");
		read.nk.Insert("conv_b");
		read.nk.Insert("conv_tick_ms");
		read.nk.Insert("conv_dtsum_ms");
		read.nk.Insert("conv_frame");
		read.nv.Insert(m_RdY);
		read.nv.Insert(m_RdMo);
		read.nv.Insert(m_RdD);
		read.nv.Insert(m_RdH);
		read.nv.Insert(m_RdMi);
		read.nv.Insert(m_AppliedTimeMult);
		read.nv.Insert(m_RdOvAct);
		read.nv.Insert(m_RdFogAct);
		read.nv.Insert(m_RdRainAct);
		read.nv.Insert(m_RdOvFor);
		read.nv.Insert(m_RdFogFor);
		read.nv.Insert(m_RdRainFor);
		read.nv.Insert(m_RdFrozenB);
		read.nv.Insert(m_RdMissionB);
		read.nv.Insert(m_EnvSetCount);
		read.nv.Insert(m_Probe.NowMs());
		float dtsum = 0.0;
		if (m_HasSet)
		{
			dtsum = m_LastSetDtSumMs;
		}
		read.nv.Insert(dtsum);
		read.nv.Insert(m_Probe.m_Frame);
		read.nv.Insert(m_LastSetTickMs);
		read.nv.Insert(m_DateSetTickMs);
		read.nv.Insert(m_ConvB);
		read.nv.Insert(m_ConvTickMs);
		read.nv.Insert(m_ConvDtSumMs);
		read.nv.Insert(m_ConvFrame);
	}

	bool AllowedSetKey(string key)
	{
		if (key == "year_n" || key == "month_n" || key == "day_n" || key == "hour_n" || key == "minute_n")
		{
			return true;
		}
		if (key == "overcast" || key == "fog" || key == "rain" || key == "time_mult")
		{
			return true;
		}
		if (key == "interp_s" || key == "min_dur_s" || key == "ft_min_s" || key == "ft_max_s")
		{
			return true;
		}
		return false;
	}

	bool ValidateEnvSet(DSBX_QA_Args args)
	{
		if (args.nk.Count() == 0)
		{
			return false;
		}
		int i = 0;
		while (i < args.nk.Count())
		{
			if (!AllowedSetKey(args.nk.Get(i)))
			{
				return false;
			}
			if (!m_Probe.IsFiniteF(args.nv.Get(i)))
			{
				return false;
			}
			i = i + 1;
		}
		bool hasDate = HasNum(args, "year_n") || HasNum(args, "month_n") || HasNum(args, "day_n") || HasNum(args, "hour_n") || HasNum(args, "minute_n");
		bool fullDate = HasNum(args, "year_n") && HasNum(args, "month_n") && HasNum(args, "day_n") && HasNum(args, "hour_n") && HasNum(args, "minute_n");
		if (hasDate && !fullDate)
		{
			return false;
		}
		if (fullDate)
		{
			float yF;
			float moF;
			float dF;
			float hF;
			float miF;
			GetNum(args, "year_n", yF);
			GetNum(args, "month_n", moF);
			GetNum(args, "day_n", dF);
			GetNum(args, "hour_n", hF);
			GetNum(args, "minute_n", miF);
			if (!m_Probe.IsIntF(yF) || !m_Probe.IsIntF(moF) || !m_Probe.IsIntF(dF) || !m_Probe.IsIntF(hF) || !m_Probe.IsIntF(miF))
			{
				return false;
			}
			int y = (int)yF;
			int mo = (int)moF;
			int d = (int)dF;
			int h = (int)hF;
			int mi = (int)miF;
			if (y < 1970 || y > 2100 || mo < 1 || mo > 12 || h < 0 || h > 23 || mi < 0 || mi > 59)
			{
				return false;
			}
			if (d < 1 || d > DaysInMonth(y, mo))
			{
				return false;
			}
		}
		float val;
		if (GetNum(args, "overcast", val) && (val < 0.0 || val > 1.0))
		{
			return false;
		}
		if (GetNum(args, "fog", val) && (val < 0.0 || val > 1.0))
		{
			return false;
		}
		if (GetNum(args, "rain", val) && (val < 0.0 || val > 1.0))
		{
			return false;
		}
		if (GetNum(args, "time_mult", val) && (val <= 0.0 || val > 64.0))
		{
			return false;
		}
		if (GetNum(args, "interp_s", val) && (val < 0.0 || val > 3600.0))
		{
			return false;
		}
		if (GetNum(args, "min_dur_s", val) && (val < 0.0 || val > 3600.0))
		{
			return false;
		}
		float ftMin = 60.0;
		float ftMax = 120.0;
		bool hasFtMin = GetNum(args, "ft_min_s", ftMin);
		bool hasFtMax = GetNum(args, "ft_max_s", ftMax);
		if ((hasFtMin || hasFtMax) && (ftMin < 10.0 || ftMin > ftMax || ftMax > 3600.0))
		{
			return false;
		}
		if (!fullDate && !HasNum(args, "time_mult") && !HasNum(args, "overcast") && !HasNum(args, "fog") && !HasNum(args, "rain"))
		{
			return false;
		}
		return true;
	}

	override void OnStartOp(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		if (op.verb == "env_set")
		{
			DoEnvSet(op, args, res);
			return;
		}
		if (op.verb == "env_read")
		{
			DoEnvRead(op, args, res);
			return;
		}
		if (op.verb == "env_watch_start")
		{
			DoWatchStart(op, args, res);
			return;
		}
		Reject(res, "unknown_verb");
	}

	void DoEnvSet(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		if (!ValidateEnvSet(args))
		{
			Reject(res, "bad_args");
			return;
		}
		if (!m_Probe.LeaseOk())
		{
			ErrorRes(res, "lease_expired");
			return;
		}
		World world = g_Game.GetWorld();
		if (!world)
		{
			ErrorRes(res, "world_unavailable");
			return;
		}
		Weather weather = g_Game.GetWeather();
		if (!weather)
		{
			ErrorRes(res, "weather_unavailable");
			return;
		}
		float interpS = 0.0;
		float minDurS = 0.0;
		float ftMinS = 60.0;
		float ftMaxS = 120.0;
		GetNum(args, "interp_s", interpS);
		GetNum(args, "min_dur_s", minDurS);
		GetNum(args, "ft_min_s", ftMinS);
		GetNum(args, "ft_max_s", ftMaxS);
		m_EnvSetCount = m_EnvSetCount + 1;
		m_HasSet = true;
		m_ActiveFault = m_Probe.GetOpFault();
		m_LastSetTickMs = m_Probe.NowMs();
		m_LastSetFrame = m_Probe.m_Frame;
		m_LastSetDtSumMs = 0.0;
		m_BlipStarted = false;
		m_BlipRestored = false;
		weather.MissionWeather(false);
		weather.SetWeatherUpdateFreeze(true);
		weather.GetOvercast().SetLimits(0.0, 1.0);
		weather.GetFog().SetLimits(0.0, 1.0);
		weather.GetRain().SetLimits(0.0, 1.0);
		weather.GetOvercast().SetForecastTimeLimits(ftMinS, ftMaxS);
		weather.GetFog().SetForecastTimeLimits(ftMinS, ftMaxS);
		weather.GetRain().SetForecastTimeLimits(ftMinS, ftMaxS);
		weather.SetRainThresholds(0.0, 1.0, 30.0);
		float yF;
		float moF;
		float dF;
		float hF;
		float miF;
		bool fullDate = GetNum(args, "year_n", yF) && GetNum(args, "month_n", moF) && GetNum(args, "day_n", dF) && GetNum(args, "hour_n", hF) && GetNum(args, "minute_n", miF);
		if (fullDate)
		{
			world.SetDate((int)yF, (int)moF, (int)dF, (int)hF, (int)miF);
			m_DateSetTickMs = m_LastSetTickMs;
			m_DateOriginTickMs = m_LastSetTickMs;
			m_BaseY = (int)yF;
			m_BaseMo = (int)moF;
			m_BaseD = (int)dF;
			m_BaseH = (int)hF;
			m_BaseMi = (int)miF;
			m_BaseMin = DateMinutes(m_BaseY, m_BaseMo, m_BaseD, m_BaseH, m_BaseMi);
			m_BaseInit = true;
		}
		float timeMult;
		if (GetNum(args, "time_mult", timeMult))
		{
			m_AppliedTimeMult = timeMult;
			if (m_ActiveFault == "time_drift")
			{
				world.SetTimeMultiplier(12.0);
			}
			else
			{
				world.SetTimeMultiplier(timeMult);
			}
		}
		float phenVal;
		if (GetNum(args, "overcast", phenVal))
		{
			float effOvInterp = interpS;
			float effOvDur = minDurS;
			if (m_ActiveFault == "forecast_only_overcast")
			{
				effOvInterp = 600.0;
				effOvDur = 600.0;
			}
			weather.GetOvercast().Set(phenVal, effOvInterp, effOvDur);
		}
		if (GetNum(args, "fog", phenVal))
		{
			float effFogInterp = interpS;
			float effFogDur = minDurS;
			if (m_ActiveFault == "forecast_only_fog")
			{
				effFogInterp = 600.0;
				effFogDur = 600.0;
			}
			weather.GetFog().Set(phenVal, effFogInterp, effFogDur);
		}
		if (GetNum(args, "rain", phenVal))
		{
			float effRainInterp = interpS;
			float effRainDur = minDurS;
			if (m_ActiveFault == "forecast_only_rain")
			{
				effRainInterp = 600.0;
				effRainDur = 600.0;
			}
			weather.GetRain().Set(phenVal, effRainInterp, effRainDur);
		}
		RefreshReadings();
		if (PredicateHolds())
		{
			m_ConvB = 1.0;
			m_ConvTickMs = m_LastSetTickMs;
			m_ConvDtSumMs = 0.0;
			m_ConvFrame = m_Probe.m_Frame;
			m_BufKind = 1.0;
		}
		else
		{
			m_ConvB = 0.0;
			m_ConvTickMs = -1.0;
			m_ConvDtSumMs = -1.0;
			m_ConvFrame = -1.0;
			m_BufKind = 0.0;
		}
		m_BufTickMs = m_Probe.NowMs();
		m_BufFrame = m_Probe.m_Frame;
		m_BufY = m_RdY;
		m_BufMo = m_RdMo;
		m_BufD = m_RdD;
		m_BufH = m_RdH;
		m_BufMi = m_RdMi;
		m_BufOvAct = m_RdOvAct;
		m_BufFogAct = m_RdFogAct;
		m_BufRainAct = m_RdRainAct;
		m_BufOvFor = m_RdOvFor;
		m_BufFogFor = m_RdFogFor;
		m_BufRainFor = m_RdRainFor;
		m_BufFrozenB = m_RdFrozenB;
		m_BufMissionB = m_RdMissionB;
		m_BufValid = true;
		FillSnapshot(res.read);
	}

	void DoEnvRead(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		int i = 0;
		while (i < args.nk.Count())
		{
			if (args.nk.Get(i) != "sim_dt_ms")
			{
				Reject(res, "bad_args");
				return;
			}
			if (!m_Probe.IsFiniteF(args.nv.Get(i)) || args.nv.Get(i) < 0.0)
			{
				Reject(res, "bad_args");
				return;
			}
			i = i + 1;
		}
		if (!g_Game.GetWorld())
		{
			ErrorRes(res, "world_unavailable");
			return;
		}
		if (!g_Game.GetWeather())
		{
			ErrorRes(res, "weather_unavailable");
			return;
		}
		RefreshReadings();
		FillSnapshot(res.read);
	}

	void ResetP(float tickMs, float dtsumMs, float frame)
	{
		m_PStartTickMs = tickMs;
		m_PStartDtsumMs = dtsumMs;
		m_PCutFrame = frame;
		m_PMaxDtMs = 0.0;
		m_POvMin = 1000000000.0;
		m_POvMax = -1000000000.0;
		m_PFogMin = 1000000000.0;
		m_PFogMax = -1000000000.0;
		m_PRainMin = 1000000000.0;
		m_PRainMax = -1000000000.0;
		m_PFrozenMinB = 1.0;
		m_PMissionMaxB = 0.0;
		m_PWorstErr = -1.0;
		m_PWorstTickMs = tickMs;
		m_PWorstY = m_RdY;
		m_PWorstMo = m_RdMo;
		m_PWorstD = m_RdD;
		m_PWorstH = m_RdH;
		m_PWorstMi = m_RdMi;
	}

	void StoreLastRow()
	{
		m_HasLastRow = true;
		m_LastOvAct = m_RdOvAct;
		m_LastFogAct = m_RdFogAct;
		m_LastRainAct = m_RdRainAct;
		m_LastFrozenB = m_RdFrozenB;
		m_LastMissionB = m_RdMissionB;
		m_LastY = m_RdY;
		m_LastMo = m_RdMo;
		m_LastD = m_RdD;
		m_LastH = m_RdH;
		m_LastMi = m_RdMi;
	}

	bool EmitRow(float kind, float sliceFrames, float sliceDur, float sliceMaxDt, bool single)
	{
		float ovMin = m_POvMin;
		float ovMax = m_POvMax;
		float fogMin = m_PFogMin;
		float fogMax = m_PFogMax;
		float rainMin = m_PRainMin;
		float rainMax = m_PRainMax;
		float frozenMin = m_PFrozenMinB;
		float missionMax = m_PMissionMaxB;
		float worstTick = m_PWorstTickMs;
		int worstY = m_PWorstY;
		int worstMo = m_PWorstMo;
		int worstD = m_PWorstD;
		int worstH = m_PWorstH;
		int worstMi = m_PWorstMi;
		if (single)
		{
			ovMin = m_RdOvAct;
			ovMax = m_RdOvAct;
			fogMin = m_RdFogAct;
			fogMax = m_RdFogAct;
			rainMin = m_RdRainAct;
			rainMax = m_RdRainAct;
			frozenMin = m_RdFrozenB;
			missionMax = m_RdMissionB;
			worstTick = m_Probe.NowMs();
			worstY = m_RdY;
			worstMo = m_RdMo;
			worstD = m_RdD;
			worstH = m_RdH;
			worstMi = m_RdMi;
		}
		if (!single && m_PWorstErr < 0.0)
		{
			worstTick = m_Probe.NowMs();
			worstY = m_RdY;
			worstMo = m_RdMo;
			worstD = m_RdD;
			worstH = m_RdH;
			worstMi = m_RdMi;
		}
		array<float> vals = new array<float>();
		vals.Insert(m_WatchSeq);
		vals.Insert(kind);
		vals.Insert(m_Probe.m_Frame);
		vals.Insert(m_Probe.NowMs());
		float dtsumNow = 0.0;
		if (m_HasSet)
		{
			dtsumNow = m_LastSetDtSumMs;
		}
		vals.Insert(dtsumNow);
		vals.Insert(m_RdY);
		vals.Insert(m_RdMo);
		vals.Insert(m_RdD);
		vals.Insert(m_RdH);
		vals.Insert(m_RdMi);
		vals.Insert(m_RdOvAct);
		vals.Insert(m_RdFogAct);
		vals.Insert(m_RdRainAct);
		vals.Insert(m_RdOvFor);
		vals.Insert(m_RdFogFor);
		vals.Insert(m_RdRainFor);
		vals.Insert(m_RdFrozenB);
		vals.Insert(m_RdMissionB);
		vals.Insert(sliceFrames);
		vals.Insert(sliceDur);
		vals.Insert(sliceMaxDt);
		vals.Insert(ovMin);
		vals.Insert(ovMax);
		vals.Insert(fogMin);
		vals.Insert(fogMax);
		vals.Insert(rainMin);
		vals.Insert(rainMax);
		vals.Insert(frozenMin);
		vals.Insert(missionMax);
		vals.Insert(worstTick);
		vals.Insert(worstY);
		vals.Insert(worstMo);
		vals.Insert(worstD);
		vals.Insert(worstH);
		vals.Insert(worstMi);
		array<string> svals = new array<string>();
		bool ok = m_Jobs.AppendRow(m_WatchJobId, vals, svals);
		if (ok)
		{
			m_WatchSeq = m_WatchSeq + 1;
			StoreLastRow();
		}
		return ok;
	}

	bool EmitBufferRow()
	{
		array<float> vals = new array<float>();
		vals.Insert(0.0);
		vals.Insert(m_BufKind);
		vals.Insert(m_BufFrame);
		vals.Insert(m_BufTickMs);
		vals.Insert(0.0);
		vals.Insert(m_BufY);
		vals.Insert(m_BufMo);
		vals.Insert(m_BufD);
		vals.Insert(m_BufH);
		vals.Insert(m_BufMi);
		vals.Insert(m_BufOvAct);
		vals.Insert(m_BufFogAct);
		vals.Insert(m_BufRainAct);
		vals.Insert(m_BufOvFor);
		vals.Insert(m_BufFogFor);
		vals.Insert(m_BufRainFor);
		vals.Insert(m_BufFrozenB);
		vals.Insert(m_BufMissionB);
		vals.Insert(1.0);
		vals.Insert(0.0);
		vals.Insert(0.0);
		vals.Insert(m_BufOvAct);
		vals.Insert(m_BufOvAct);
		vals.Insert(m_BufFogAct);
		vals.Insert(m_BufFogAct);
		vals.Insert(m_BufRainAct);
		vals.Insert(m_BufRainAct);
		vals.Insert(m_BufFrozenB);
		vals.Insert(m_BufMissionB);
		vals.Insert(m_BufTickMs);
		vals.Insert(m_BufY);
		vals.Insert(m_BufMo);
		vals.Insert(m_BufD);
		vals.Insert(m_BufH);
		vals.Insert(m_BufMi);
		array<string> svals = new array<string>();
		bool ok = m_Jobs.AppendRow(m_WatchJobId, vals, svals);
		if (ok)
		{
			m_WatchSeq = 1;
			m_HasLastRow = true;
			m_LastOvAct = m_BufOvAct;
			m_LastFogAct = m_BufFogAct;
			m_LastRainAct = m_BufRainAct;
			m_LastFrozenB = m_BufFrozenB;
			m_LastMissionB = m_BufMissionB;
			m_LastY = m_BufY;
			m_LastMo = m_BufMo;
			m_LastD = m_BufD;
			m_LastH = m_BufH;
			m_LastMi = m_BufMi;
		}
		return ok;
	}

	void DoWatchStart(DSBX_QA_Op op, DSBX_QA_Args args, DSBX_QA_Result res)
	{
		int i = 0;
		while (i < args.nk.Count())
		{
			string key = args.nk.Get(i);
			if (key != "duration_ms" && key != "sample_step_ms" && key != "converge_budget_ms" && key != "sim_run_ms")
			{
				Reject(res, "bad_args");
				return;
			}
			if (!m_Probe.IsFiniteF(args.nv.Get(i)))
			{
				Reject(res, "bad_args");
				return;
			}
			i = i + 1;
		}
		float durationMs;
		float stepMs;
		if (!GetNum(args, "duration_ms", durationMs) || !GetNum(args, "sample_step_ms", stepMs))
		{
			Reject(res, "bad_args");
			return;
		}
		float budgetMs = 1000.0;
		GetNum(args, "converge_budget_ms", budgetMs);
		float simRunMs = 0.0;
		GetNum(args, "sim_run_ms", simRunMs);
		if (durationMs <= 0.0 || stepMs <= 0.0 || budgetMs <= 0.0 || simRunMs < 0.0)
		{
			Reject(res, "bad_args");
			return;
		}
		if (!m_Probe.LeaseOk())
		{
			ErrorRes(res, "lease_expired");
			return;
		}
		string err = m_Jobs.StartJob(this, op.op_id, "env", m_WatchNcol, m_NoScol, 4, 4096, 900000.0, "stop");
		if (err != "")
		{
			Reject(res, err);
			return;
		}
		m_WatchActive = true;
		m_WatchJobId = op.op_id;
		m_WatchDurationMs = durationMs;
		m_WatchStepMs = stepMs;
		m_WatchBudgetMs = budgetMs;
		m_WatchSeq = 0;
		m_WatchPhase2 = false;
		m_WatchTimeoutDone = false;
		m_WatchEventN = 0;
		m_HasLastRow = false;
		RefreshReadings();
		if (m_BufValid)
		{
			EmitBufferRow();
			if (m_BufKind == 1.0)
			{
				m_WatchPhase2 = true;
				ResetP(m_BufTickMs, 0.0, m_BufFrame);
			}
		}
		else
		{
			if (m_ConvB == 1.0)
			{
				EmitRow(1.0, 1.0, 0.0, 0.0, true);
				m_WatchPhase2 = true;
				ResetP(m_Probe.NowMs(), m_LastSetDtSumMs, m_Probe.m_Frame);
			}
			else
			{
				EmitRow(0.0, 1.0, 0.0, 0.0, true);
			}
		}
		m_Jobs.FillStartRead(res.read, op.op_id, "env");
	}

	void ApplyBlipCrossings()
	{
		World world = g_Game.GetWorld();
		if (!world)
		{
			return;
		}
		if (!m_BlipStarted && m_LastSetDtSumMs >= 5000.0)
		{
			if (m_WatchActive && m_Jobs.IsDeadmanTripped(m_WatchJobId))
			{
				m_Jobs.EndJob(m_WatchJobId, "failed", "lease_expired");
				return;
			}
			m_BlipStarted = true;
			int by;
			int bmo;
			int bd;
			int bh;
			int bmi;
			MinutesToDate(ExpectedMin(m_Probe.NowMs()) + 10.0, by, bmo, bd, bh, bmi);
			world.SetDate(by, bmo, bd, bh, bmi);
		}
		if (!m_BlipRestored && m_LastSetDtSumMs >= 10000.0)
		{
			if (m_WatchActive && m_Jobs.IsDeadmanTripped(m_WatchJobId))
			{
				m_Jobs.EndJob(m_WatchJobId, "failed", "lease_expired");
				return;
			}
			m_BlipRestored = true;
			int ry;
			int rmo;
			int rd;
			int rh;
			int rmi;
			MinutesToDate(ExpectedMin(m_Probe.NowMs()), ry, rmo, rd, rh, rmi);
			world.SetDate(ry, rmo, rd, rh, rmi);
		}
	}

	override void OnTick(float timeslice)
	{
		float dtMs = timeslice * 1000.0;
		if (m_HasSet)
		{
			m_LastSetDtSumMs = m_LastSetDtSumMs + dtMs;
		}
		if (!RefreshReadings())
		{
			return;
		}
		if (m_HasSet && m_ActiveFault == "time_blip")
		{
			ApplyBlipCrossings();
			RefreshReadings();
		}
		if (m_HasSet && m_ConvB == 0.0 && PredicateHolds())
		{
			m_ConvB = 1.0;
			m_ConvTickMs = m_Probe.NowMs();
			m_ConvDtSumMs = m_LastSetDtSumMs;
			m_ConvFrame = m_Probe.m_Frame;
		}
		if (!m_WatchActive)
		{
			return;
		}
		if (m_Jobs.GetState(m_WatchJobId) != "running")
		{
			m_WatchActive = false;
			return;
		}
		if (m_Jobs.IsDeadmanTripped(m_WatchJobId))
		{
			m_Jobs.EndJob(m_WatchJobId, "failed", "lease_expired");
			return;
		}
		if (!m_WatchPhase2)
		{
			if (m_ConvB == 1.0)
			{
				EmitRow(1.0, 1.0, 0.0, dtMs, true);
				m_WatchPhase2 = true;
				ResetP(m_Probe.NowMs(), m_LastSetDtSumMs, m_Probe.m_Frame);
				return;
			}
			if (!m_WatchTimeoutDone && (m_Probe.NowMs() - m_LastSetTickMs > m_WatchBudgetMs || m_LastSetDtSumMs > m_WatchBudgetMs))
			{
				EmitRow(2.0, 1.0, dtMs, dtMs, true);
				m_WatchTimeoutDone = true;
				m_WatchPhase2 = true;
				ResetP(m_Probe.NowMs(), m_LastSetDtSumMs, m_Probe.m_Frame);
				return;
			}
			return;
		}
		m_PMaxDtMs = MaxF(m_PMaxDtMs, dtMs);
		m_POvMin = MinF(m_POvMin, m_RdOvAct);
		m_POvMax = MaxF(m_POvMax, m_RdOvAct);
		m_PFogMin = MinF(m_PFogMin, m_RdFogAct);
		m_PFogMax = MaxF(m_PFogMax, m_RdFogAct);
		m_PRainMin = MinF(m_PRainMin, m_RdRainAct);
		m_PRainMax = MaxF(m_PRainMax, m_RdRainAct);
		m_PFrozenMinB = MinF(m_PFrozenMinB, m_RdFrozenB);
		m_PMissionMaxB = MaxF(m_PMissionMaxB, m_RdMissionB);
		float errNow = FrameDateErr(m_Probe.NowMs());
		if (errNow > m_PWorstErr)
		{
			m_PWorstErr = errNow;
			m_PWorstTickMs = m_Probe.NowMs();
			m_PWorstY = m_RdY;
			m_PWorstMo = m_RdMo;
			m_PWorstD = m_RdD;
			m_PWorstH = m_RdH;
			m_PWorstMi = m_RdMi;
		}
		if (m_HasLastRow && m_WatchEventN < 64)
		{
			bool dateChanged = m_RdY != m_LastY || m_RdMo != m_LastMo || m_RdD != m_LastD || m_RdH != m_LastH || m_RdMi != m_LastMi;
			bool weatherChanged = m_Probe.AbsF(m_RdOvAct - m_LastOvAct) > 0.005 || m_Probe.AbsF(m_RdFogAct - m_LastFogAct) > 0.005 || m_Probe.AbsF(m_RdRainAct - m_LastRainAct) > 0.005;
			bool flagsChanged = m_RdFrozenB != m_LastFrozenB || m_RdMissionB != m_LastMissionB;
			if (weatherChanged || flagsChanged || (dateChanged && errNow > 0.5))
			{
				if (EmitRow(4.0, 1.0, dtMs, dtMs, true))
				{
					m_WatchEventN = m_WatchEventN + 1;
				}
			}
		}
		float originTick = m_LastSetTickMs;
		float originDtsum = 0.0;
		if (m_ConvB == 1.0)
		{
			originTick = m_ConvTickMs;
			originDtsum = m_ConvDtSumMs;
		}
		if (m_LastSetDtSumMs - originDtsum >= m_WatchDurationMs && m_Probe.NowMs() - originTick >= m_WatchDurationMs)
		{
			float finalFrames = m_Probe.m_Frame - m_PCutFrame;
			float finalDur = m_LastSetDtSumMs - m_PStartDtsumMs;
			EmitRow(5.0, finalFrames, finalDur, m_PMaxDtMs, false);
			m_Jobs.EndJob(m_WatchJobId, "done", "");
			return;
		}
		if (m_LastSetDtSumMs - m_PStartDtsumMs >= m_WatchStepMs)
		{
			float sliceFrames = m_Probe.m_Frame - m_PCutFrame;
			float sliceDur = m_LastSetDtSumMs - m_PStartDtsumMs;
			EmitRow(3.0, sliceFrames, sliceDur, m_PMaxDtMs, false);
			ResetP(m_Probe.NowMs(), m_LastSetDtSumMs, m_Probe.m_Frame);
		}
	}

	override void OnJobEnd(string job_id, string state, string reason)
	{
		if (job_id == m_WatchJobId)
		{
			m_WatchActive = false;
		}
	}

	override void OnShutdown()
	{
		m_WatchActive = false;
	}
}


