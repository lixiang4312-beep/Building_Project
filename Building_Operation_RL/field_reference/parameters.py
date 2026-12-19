import numpy as np

parameter = {}
# fmi_gym parameter
parameter['seed'] = 1
parameter['store_data'] = True

# fmu parameter
dtype = np.float64
parameter['fmu_step_size'] = 600  # s, = 3600 / 6 timesteps per hour of the model
parameter['fmu_path'] = 'Res_Flat2_IDF_9_6_EMSv1_final_co2v3_RL.fmu'
parameter['fmu_start_time'] = 0 * 60 * 60 * 24  # day 0, 1 Jan 00:00
parameter['fmu_warmup_time'] = None  # no fmi_gym warm-up: the controller acts from the start
parameter['fmu_final_time'] = 365 * 60 * 60 * 24  # day 365, 1 Jan 00:00

# data exchange parameter
parameter['action_names'] = ["RL_HeatSP_FMU","RL_CoolSP_FMU","RL_BlindE_FMU","RL_BlindS_FMU","RL_NatVent_FMU"]
parameter['action_min'] = np.array([12,24,0,0,0], dtype=np.float64)
parameter['action_max'] = np.array([22,30,1,1,1], dtype=np.float64)
parameter['observation_names'] = ["Zone_Mean_Air_Temperature_ZONA3","Zone_Mean_Air_Temperature_ZONA4","Zone_Mean_Air_Temperature_ZONA2","Zone_Thermal_Comfort_Fanger_Model_PPD_ZONA3","Zone_Thermal_Comfort_Fanger_Model_PPD_ZONA4","Zone_Thermal_Comfort_Fanger_Model_PPD_ZONA2","Zone_Thermal_Comfort_Fanger_Model_PPD_ZONA1","Zone_People_Occupant_Count_ZONA3","Zone_People_Occupant_Count_ZONA4","Zone_People_Occupant_Count_ZONA2","Zone_People_Occupant_Count_ZONA1","Zone_Thermostat_Cooling_Setpoint_Temperature_ZONA3","Zone_Thermostat_Cooling_Setpoint_Temperature_ZONA4","Zone_Thermostat_Cooling_Setpoint_Temperature_ZONA2","Zone_Ventilation_Air_Change_Rate_ZONA3","Zone_Ventilation_Air_Change_Rate_ZONA4","Zone_Ventilation_Air_Change_Rate_ZONA2","Zone_Ventilation_Air_Change_Rate_ZONA1","Surface_Shading_Device_Is_On_Time_Fraction_ZONA4_WALL_2_0_0_0_0_0_WIN","Surface_Shading_Device_Is_On_Time_Fraction_ZONA2_WALL_2_0_0_0_0_0_WIN","Surface_Shading_Device_Is_On_Time_Fraction_ZONA2_WALL_3_0_0_0_0_0_WIN","Surface_Shading_Device_Is_On_Time_Fraction_ZONA1_WALL_8_0_0_0_0_0_WIN","Surface_Shading_Device_Is_On_Time_Fraction_ZONA1_WALL_9_0_0_0_0_0_WIN","Site_Outdoor_Air_Drybulb_Temperature","Site_Direct_Solar_Radiation_Rate_per_Area","DistrictHeating_Facility","DistrictCooling_Facility","DistrictHeating_HVAC","InteriorLights_Electricity","Zone_Mean_Air_Temperature_ZONA1","Zone_Thermostat_Cooling_Setpoint_Temperature_ZONA1","Surface_Shading_Device_Is_On_Time_Fraction_ZONA1_WALL_2_0_0_0_0_0_WIN","WaterSystems_DistrictHeating","DistrictHeating_Plant","Zone_Air_CO2_Concentration_ZONA3","Zone_Air_CO2_Concentration_ZONA4","Zone_Air_CO2_Concentration_ZONA2","Zone_Air_CO2_Concentration_ZONA1"]
parameter['reward_names'] = []