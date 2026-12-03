class CfgPatches
{
	class DayZSandbox_QA_FC
	{
		units[] = {};
		weapons[] = {};
		requiredVersion = 0.1;
		requiredAddons[] = {"DZ_Data", "DayZSandbox"};
	};
};

class CfgMods
{
	class DayZSandbox_QA_FC
	{
		dir = "DayZSandbox_QA_FC";
		name = "DayZSandbox_QA_FC";
		type = "mod";
		dependencies[] = {"Mission"};
		class defs
		{
			class missionScriptModule
			{
				value = "";
				files[] = {"DayZSandbox_QA_FC/scripts/5_Mission"};
			};
		};
	};
};
