class CfgPatches
{
	class DayZSandbox_QA_F4
	{
		units[] = {};
		weapons[] = {};
		requiredVersion = 0.1;
		requiredAddons[] = {"DZ_Data", "DayZSandbox"};
	};
};

class CfgMods
{
	class DayZSandbox_QA_F4
	{
		dir = "DayZSandbox_QA_F4";
		name = "DayZSandbox_QA_F4";
		type = "mod";
		dependencies[] = {"Mission"};
		class defs
		{
			class missionScriptModule
			{
				value = "";
				files[] = {"DayZSandbox_QA_F4/scripts/5_Mission"};
			};
		};
	};
};
