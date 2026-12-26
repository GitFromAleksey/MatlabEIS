#include <Arduino.h>
#include "battery.h"

#ifdef __cplusplus
extern "C" {
#endif


#define LION    "LION"
#define SODIUM  "SOD"
#define NMC     "NMC"
#define TI      "TI"
#define FE      "FER"

const char* BATT_TYPE_STR(battery_type_t batt_type)
{
  const char* ch = "ch";

  switch (batt_type)
  {
    case BAT_LION:    ch = LION;    break;
    case BAT_SODIUM:  ch = SODIUM;  break;
    case BAT_NMC:     ch = NMC;     break;
    case BAT_TI:      ch = TI;      break;
    case BAT_FE:      ch = FE;      break;
    default:
      ch = "default";
      break;
  }

  return ch;
}
// ----------------------------------------------------------------------------
#define STATE_NONE        "NONE"
#define INIT              "INIT"
#define CHARGE            "CHARGE"
// #define CHARGE_IN_CYCLE   ""//"CHARGE_IN_CYCLE"
#define CHARGE_RELAX      "CHARGE_RELAX"
#define DISCHARGE_RELAX   "DIS_RELAX"
// #define DISCHARGE_MESUR   ""//"DIS_MESUR"
#define PRE_DISCHARGE     "PRE_DIS"
// #define CHARGE_2          ""//"CHARGE_2"
#define DISCHARGE_FULL    ""//"DISCHARGE_FULL"
#define CALIB             ""//"BATT_STATE_CALIB"
// ----------------------------------------------------------------------------
const char* BATT_STATE_STR(batt_state_t batt_mode)
{
  const char* ch = "ch";

  switch (batt_mode)
  {
    case BATT_STATE_NONE:             ch = STATE_NONE;      break;
    case BATT_STATE_INIT:             ch = INIT;            break;
    case BATT_STATE_CHARGE:           ch = CHARGE;          break;
    // case BATT_STATE_CHARGE_IN_CYCLE:  ch = CHARGE_IN_CYCLE; break;
    case BATT_STATE_CHARGE_RELAX:     ch = CHARGE_RELAX;    break;
    case BATT_STATE_DISCHARGE_RELAX:  ch = DISCHARGE_RELAX; break;
    // case BATT_STATE_DISCHARGE_MESUR:  ch = DISCHARGE_MESUR; break;
    case BATT_STATE_PRE_DISCHARGE:    ch = PRE_DISCHARGE;   break;
    // case BATT_STATE_CHARGE_2:         ch = CHARGE_2;        break;
    // case BATT_STATE_DISCHARGE_FULL:   ch = DISCHARGE_FULL;  break;
    // case BATT_STATE_CALIB:            ch = CALIB;           break;
    default:
      ch = "default";
      break;
  }

  return ch;
}
// ----------------------------------------------------------------------------
static battery_chemistry_t BatLion = 
{
  .bat_type   = BAT_LION,

  .max_lim_voltage   = 4.3f,
  .min_lim_voltage   = 3.0f,

  .cycle_max_voltage = 4.2f,
  .cycle_min_voltage = 3.2f,
};
// ----------------------------------------------------------------------------
static battery_chemistry_t BatSodium = 
{
  .bat_type   = BAT_SODIUM,

  .max_lim_voltage   = 4.2f,
  .min_lim_voltage   = 1.4f,

  .cycle_max_voltage = 4.1f,
  .cycle_min_voltage = 1.5f
};
// ----------------------------------------------------------------------------
static battery_chemistry_t BatNMC =
{
  .bat_type   = BAT_NMC,

  .max_lim_voltage   = 4.3f,
  .min_lim_voltage   = 2.65f,

  .cycle_max_voltage = 4.2f,
  .cycle_min_voltage = 2.75f
};
// ----------------------------------------------------------------------------
static battery_chemistry_t BatTitanat =
{
  .bat_type   = BAT_TI,

  .max_lim_voltage   = 2.9f,
  .min_lim_voltage   = 1.1f,

  .cycle_max_voltage = 2.8f,
  .cycle_min_voltage = 1.2f
};
// ----------------------------------------------------------------------------
static battery_chemistry_t BatFerrum =
{
  .bat_type   = BAT_FE,

  .max_lim_voltage   = 2.9f,
  .min_lim_voltage   = 1.1f,

  .cycle_max_voltage = 3.65f,
  .cycle_min_voltage = 2.5f
};
// ----------------------------------------------------------------------------
void BatteryChemistryInit(battery_t *bat, battery_type_t bat_type)
{
  battery_chemistry_t *p_bat_chem = nullptr;

  switch(bat_type)
  {
    case BAT_LION:
      p_bat_chem = &BatLion;
      break;
    case BAT_SODIUM:
      p_bat_chem = &BatSodium;
      break;
    case BAT_NMC:
      p_bat_chem = &BatNMC;
      break;
    case BAT_TI:
      p_bat_chem = &BatTitanat;
      break;
    case BAT_FE:
      p_bat_chem = &BatFerrum;
      break;
    default:
      break;
  }

  if(p_bat_chem == nullptr)
    return;

  bat->bat_type          = p_bat_chem->bat_type;
  bat->max_lim_voltage   = p_bat_chem->max_lim_voltage;
  bat->min_lim_voltage   = p_bat_chem->min_lim_voltage;
  bat->cycle_max_voltage = p_bat_chem->cycle_max_voltage;
  bat->cycle_min_voltage = p_bat_chem->cycle_min_voltage;
}
// ----------------------------------------------------------------------------
void BatteryInfoPrint(battery_t *bat)
{
  Serial.println();
  for(int i = 0; i < 80; ++i)
    Serial.print(F("-"));
  Serial.println();

  Serial.print(F("{batt_state:\t\t")); Serial.print(BATT_STATE_STR(bat->batt_state)); Serial.println(F(",")); // batt_state_t
  Serial.print(F("bat_type:\t\t")); Serial.print(BATT_TYPE_STR(bat->bat_type)); Serial.println(F(",")); // battery_type_t
  Serial.print(F("bat_num:\t\t")); Serial.print(bat->bat_num); Serial.println(F(",")); // uint8_t

  // текущие параметры
  Serial.print(F("voltage:\t\t")); Serial.print(bat->voltage); Serial.println(F(",")); // float
  Serial.print(F("current:\t\t")); Serial.print(bat->current); Serial.println(F(",")); // float
  // float target_current;
  Serial.print(F("pwm:\t\t\t")); Serial.print(bat->pwm); Serial.println(F(",")); // int16_t
  Serial.print(F("pwm_max:\t\t")); Serial.print(bat->pwm_max); Serial.println(F(",")); // int16_t

  Serial.print(F("routine_millis:\t\t")); Serial.print(bat->routine_millis); Serial.println(F(",")); //millis_t
  Serial.print(F("relax_mesure:\t\t")); Serial.print(bat->relax_mesure); Serial.println(F(",")); // seconds_t

  Serial.print(F("max_lim_voltage:\t")); Serial.print(bat->max_lim_voltage); Serial.println(F(",")); // float
  Serial.print(F("min_lim_voltage:\t")); Serial.print(bat->min_lim_voltage); Serial.println(F(",")); // float

  // параметры циклирования батареи
  Serial.print(F("cycle_charge_current:\t")); Serial.print(bat->cycle_charge_current); Serial.println(F(",")); // float
  Serial.print(F("cycle_discharge_current:")); Serial.print(bat->cycle_discharge_current); Serial.println(F(",")); // float
  Serial.print(F("cycle_max_voltage:\t")); Serial.print(bat->cycle_max_voltage); Serial.println(F(",")); // float
  Serial.print(F("cycle_min_voltage:\t")); Serial.print(bat->cycle_min_voltage); Serial.println(F(",")); // float
  Serial.print(F("cycles_before_mesure:\t")); Serial.print(bat->cycles_before_mesure); Serial.println(F("}")); // uint8_t

  for(int i = 0; i < 80; ++i)
    Serial.print(F("-"));
  Serial.println();
}
// ----------------------------------------------------------------------------

#ifdef __cplusplus
}
#endif
