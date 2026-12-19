#include "battery.h"

#ifdef __cplusplus
extern "C" {
#endif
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
  .min_lim_voltage   = 3.1f,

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

#ifdef __cplusplus
}
#endif
