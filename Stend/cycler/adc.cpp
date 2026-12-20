#include <stddef.h>
#include "adc.h"

typedef struct
{
  uint16_t adc;
  float voltage;
} AdcCalibrationPoint;

const AdcCalibrationPoint cal_table[] =
{
  {  15, 0.08f },
  {  98, 0.50f },
  { 202, 1.01f },
  { 303, 1.50f },
  { 406, 2.00f },
  { 509, 2.50f },
  { 612, 3.00f },
  { 651, 3.20f },
  { 714, 3.50f },
  { 734, 3.60f },
  { 815, 4.00f },
  { 854, 4.20f },
  { 915, 4.50f },
  { 1018,5.00f },
  { 1023,5.07f }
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

void AdcFilter(adc_channel_t *ch, uint16_t new_val)
{
  if( (ch->div == 0) || (ch->div > 6) )
    ch->div = 3;

  ch->raw = new_val;
  ch->accum -= ch->accum>>ch->div;
  ch->accum += ch->raw;
  ch->filtred = ch->accum>>ch->div;
}
