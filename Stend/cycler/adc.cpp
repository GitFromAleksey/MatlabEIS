#include <stddef.h>
#include "adc.h"

typedef struct
{
  uint16_t adc;
  float voltage;
} AdcCalibrationPoint;

const AdcCalibrationPoint cal_table[] =
{
  { 578, 3.00f },
  { 712, 3.43f },
  { 770, 3.60f },
  { 785, 3.72f },
  { 790, 3.74f },
  { 800, 3.83f },
  { 825, 4.00f },
  { 840, 4.10f },
  { 859, 4.20f },
  { 904, 4.43f }
};
#define TABLE_SIZE (sizeof(cal_table) / sizeof(cal_table[0]))

// Функция перевода показаний АЦП в Вольты
float AdcToVoltage(uint16_t adc_val)
{
  // Ограничение снизу (если значение меньше минимального в таблице)
  if (adc_val <= cal_table[0].adc) {
    return cal_table[0].voltage;
  }

  // Ограничение сверху (если значение больше максимального в таблице)
  if (adc_val >= cal_table[TABLE_SIZE - 1].adc) {
    return cal_table[TABLE_SIZE - 1].voltage;
  }

  // Поиск нужного отрезка в таблице
  for (size_t i = 0; i < TABLE_SIZE - 1; i++) {
    if (adc_val >= cal_table[i].adc && adc_val <= cal_table[i + 1].adc) {
      uint16_t x0 = cal_table[i].adc;
      uint16_t x1 = cal_table[i + 1].adc;
      float y0 = cal_table[i].voltage;
      float y1 = cal_table[i + 1].voltage;

      // Линейная интерполяция между двумя соседними точками
      return y0 + ((float)(adc_val - x0) / (float)(x1 - x0)) * (y1 - y0);
    }
  }

  return 0.0f;  // Защитный возврат
}
