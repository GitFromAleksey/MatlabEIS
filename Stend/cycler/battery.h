#ifndef BATTERY_H
#define BATTERY_H

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include "common.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum
{
  BATT_STATE_NONE             = -1,
  BATT_STATE_INIT             = 0,  // Состояние 0 = инициализация системы
  BATT_STATE_CHARGE           = 1,  // Состояние 1 = заряд батареи
  // BATT_STATE_CHARGE_IN_CYCLE  = 2,  // Состояние 2 = разряд батареи в цикле
  BATT_STATE_CHARGE_RELAX     = 3,  // Состояние 3 = выдержка перед измерением напряжения на батарее (разряд)
  BATT_STATE_DISCHARGE_RELAX  = 5,  // Состояние 5 = выдержка перед измерением напряжения на батарее (заряд)
  // BATT_STATE_DISCHARGE_MESUR  = 6,  // Состояние 6 = разряд батареи постоянным током (измерительный)
  BATT_STATE_PRE_DISCHARGE    = 11, // Состояние 11 = разряд батареи постоянным током (предварительный)
  // BATT_STATE_CHARGE_2         = 12, // Состояние 12 = заряд батареи
  // BATT_STATE_DISCHARGE_FULL   = 13,  // Состояние 13 = разряд батареи постоянным током (после полного заряда)
  // BATT_STATE_CALIB

} batt_state_t;

typedef enum
{
  BAT_LION = 0,
  BAT_SODIUM,
  BAT_NMC,
  BAT_TI,
  BAT_FE
} battery_type_t;

typedef struct
{
  batt_state_t   batt_state; // режим работы батареи
  battery_type_t bat_type;
  uint8_t        bat_num;

// текущие параметры
  float voltage;
  float current;
  // float target_current;
  int16_t pwm;
  int16_t pwm_max;

  millis_t routine_millis;
  seconds_t relax_mesure; // ChargeMeasureLength // Длительность выдержки перед измерением напряжения, с

  float max_lim_voltage; // 4.3f
  float min_lim_voltage; // 3.0f

// параметры циклирования батареи
  float cycle_charge_current;
  float cycle_discharge_current;
  float cycle_max_voltage;
  float cycle_min_voltage;
  uint8_t cycles_before_mesure; // MeasureCapacityCycles

  pid_regulator_t PID_Controller;

  void (*batt_connect)(bool conn_disc); // подключение/отключение батареи к схеме
  void (*batt_chrg_disch)(bool chrg_disch); // включение заряда/разряда
  void (*set_pwm)(uint16_t pwm);
  float (*get_voltage)(void);
  float (*get_current)(void);

} battery_t;
#define ROUTINE_MILLIS    (millis_t)100u

typedef struct
{
  battery_type_t bat_type;

  float max_lim_voltage;
  float min_lim_voltage;

  float cycle_max_voltage;
  float cycle_min_voltage;
} battery_chemistry_t;

void BatteryChemistryInit(battery_t *bat, battery_type_t bat_type);
const char* BATT_STATE_STR(batt_state_t batt_mode);
void BatteryInfoPrint(battery_t *bat);

#ifdef __cplusplus
}
#endif

#endif /* BATTERY_H */
