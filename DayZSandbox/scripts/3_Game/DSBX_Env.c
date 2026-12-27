class DSBX_Env : Managed
{
	string Apply(DSBX_Args args)
	{
		if (!args)
		{
			return "bad_args";
		}
		if (!args.e_date)
		{
			return "bad_args";
		}
		if (args.e_date.Count() != 5)
		{
			return "bad_args";
		}
		int year = args.e_date.Get(0);
		int month = args.e_date.Get(1);
		int day = args.e_date.Get(2);
		int hour = args.e_date.Get(3);
		int minute = args.e_date.Get(4);
		if (month < 1 || month > 12)
		{
			return "bad_args";
		}
		if (day < 1 || day > 31)
		{
			return "bad_args";
		}
		if (hour < 0 || hour > 23)
		{
			return "bad_args";
		}
		if (minute < 0 || minute > 59)
		{
			return "bad_args";
		}
		if (args.e_over_m < 0 || args.e_over_m > 1000)
		{
			return "bad_args";
		}
		if (args.e_fog_m < 0 || args.e_fog_m > 1000)
		{
			return "bad_args";
		}
		if (args.e_rain_m < 0 || args.e_rain_m > 1000)
		{
			return "bad_args";
		}
		if (args.e_wind_mmps < 0 || args.e_wind_mmps > 20000)
		{
			return "bad_args";
		}
		if (args.e_snow_m < -1 || args.e_snow_m > 1000)
		{
			return "bad_args";
		}
		if (!GetGame())
		{
			return "weather_unavailable";
		}
		Weather weather = GetGame().GetWeather();
		if (!weather)
		{
			return "weather_unavailable";
		}
		World world = GetGame().GetWorld();
		if (!world)
		{
			return "weather_unavailable";
		}
		float overV = args.e_over_m / 1000.0;
		float fogV = args.e_fog_m / 1000.0;
		float rainV = args.e_rain_m / 1000.0;
		float windMs = args.e_wind_mmps / 1000.0;
		float windCap = windMs;
		if (windCap < 1.0)
		{
			windCap = 1.0;
		}
		weather.MissionWeather(false);
		weather.SetWeatherUpdateFreeze(true);
		WeatherPhenomenon overPhen = weather.GetOvercast();
		if (overPhen)
		{
			overPhen.SetLimits(0, 1);
			overPhen.Set(overV, 0, 0);
		}
		WeatherPhenomenon fogPhen = weather.GetFog();
		if (fogPhen)
		{
			fogPhen.SetLimits(0, 1);
			fogPhen.Set(fogV, 0, 0);
		}
		WeatherPhenomenon rainPhen = weather.GetRain();
		weather.SetRainThresholds(0.0, 1.0, 30.0);
		if (rainPhen)
		{
			rainPhen.SetLimits(0, 1);
			rainPhen.Set(rainV, 0, 0);
		}
		if (args.e_snow_m >= 0)
		{
			WeatherPhenomenon snowPhen = weather.GetSnowfall();
			weather.SetSnowfallThresholds(0.0, 1.0, 30.0);
			if (snowPhen)
			{
				snowPhen.SetLimits(0, 1);
				snowPhen.Set(args.e_snow_m / 1000.0, 0, 0);
			}
		}
		weather.SetWindMaximumSpeed(windCap);
		weather.SetWindSpeed(windMs);
		world.SetDate(year, month, day, hour, minute);
		return "";
	}

	string ReadJson()
	{
		int year = 0;
		int month = 0;
		int day = 0;
		int hour = 0;
		int minute = 0;
		int overM = 0;
		int fogM = 0;
		int rainM = 0;
		int windMmps = 0;
		int snowM = 0;
		int frozenN = 0;
		if (GetGame())
		{
			World world = GetGame().GetWorld();
			if (world)
			{
				world.GetDate(year, month, day, hour, minute);
			}
			Weather weather = GetGame().GetWeather();
			if (weather)
			{
				WeatherPhenomenon overPhen = weather.GetOvercast();
				if (overPhen)
				{
					overM = (int)Math.Round(overPhen.GetActual() * 1000.0);
				}
				WeatherPhenomenon fogPhen = weather.GetFog();
				if (fogPhen)
				{
					fogM = (int)Math.Round(fogPhen.GetActual() * 1000.0);
				}
				WeatherPhenomenon rainPhen = weather.GetRain();
				if (rainPhen)
				{
					rainM = (int)Math.Round(rainPhen.GetActual() * 1000.0);
				}
				windMmps = (int)Math.Round(weather.GetWindSpeed() * 1000.0);
				WeatherPhenomenon snowPhen = weather.GetSnowfall();
				if (snowPhen)
				{
					snowM = (int)Math.Round(snowPhen.GetActual() * 1000.0);
				}
				if (weather.GetWeatherUpdateFrozen())
				{
					frozenN = 1;
				}
			}
		}
		string body = "{\"env\":{\"date\":[" + year.ToString();
		body = body + "," + month.ToString();
		body = body + "," + day.ToString();
		body = body + "," + hour.ToString();
		body = body + "," + minute.ToString() + "]";
		body = body + ",\"over_m\":" + overM.ToString();
		body = body + ",\"fog_m\":" + fogM.ToString();
		body = body + ",\"rain_m\":" + rainM.ToString();
		body = body + ",\"wind_mmps\":" + windMmps.ToString();
		body = body + ",\"snow_m\":" + snowM.ToString();
		body = body + ",\"frozen\":" + frozenN.ToString() + "}}";
		return body;
	}
}
