class CfgPatches
{
	class DayZSandbox_QA_F52
	{
		units[] = {};
		weapons[] = {};
		requiredVersion = 0.1;
		requiredAddons[] = {"DZ_Data", "DayZSandbox", "DayZSandbox_Expansion"};
	};
};

class CfgMods
{
	class DayZSandbox_QA_F52
	{
		dir = "DayZSandbox_QA_F52";
		name = "DayZSandbox_QA_F52";
		type = "mod";
		dependencies[] = {"Mission"};
		class defs
		{
			class missionScriptModule
			{
				value = "";
				files[] = {"DayZSandbox_QA_F52/scripts/5_Mission"};
			};
		};
	};
};
