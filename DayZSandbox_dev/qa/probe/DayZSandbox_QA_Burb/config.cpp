class CfgPatches
{
	class DayZSandbox_QA_Burb
	{
		units[] = {};
		weapons[] = {};
		requiredVersion = 0.1;
		requiredAddons[] = {"DZ_Data"};
	};
};

class CfgMods
{
	class DayZSandbox_QA_Burb
	{
		dir = "DayZSandbox_QA_Burb";
		name = "DayZSandbox_QA_Burb";
		type = "mod";
		dependencies[] = {"Mission"};
		class defs
		{
			class missionScriptModule
			{
				value = "";
				files[] = {"DayZSandbox_QA_Burb/scripts/5_Mission"};
			};
		};
	};
};
