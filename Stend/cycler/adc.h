#ifndef _ADC_H
#define _ADC_H

#include <stdint.h>

typedef struct
{
  uint8_t div;
  uint32_t accum;
  uint16_t filtred;
  uint16_t raw;
} adc_channel_t;



float AdcToVoltage(uint16_t adc_val);
void AdcFilter(adc_channel_t *, uint16_t );

#endif /* _ADC_H */
