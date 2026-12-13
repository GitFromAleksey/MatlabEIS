#include "acs712.h"
#include <math.h>

void ACS712_Init(ACS712_Handle_t *dev, float vcc_supply, float divider_ratio, float deadband) {
    // По умолчанию ноль равен половине напряжения питания датчика (обычно 5.0В / 2 = 2.5В)
    dev->zero_voltage = vcc_supply * 0.5f;
    dev->sensitivity = ACS712_20A_SENSITIVITY;
    dev->divider_ratio = (divider_ratio > 0.0f) ? divider_ratio : 1.0f;
    dev->deadband = deadband;
}

void ACS712_CalibrateZero(ACS712_Handle_t *dev, float measured_adc_voltage) {
    // Восстанавливаем реальное напряжение на выходе датчика с учетом делителя
    dev->zero_voltage = measured_adc_voltage * dev->divider_ratio;
}

float ACS712_GetCurrent(const ACS712_Handle_t *dev, float measured_adc_voltage) {
    // 1. Вычисляем реальное напряжение на выходе ACS712 (если использовался резистивный делитель)
    float sensor_voltage = measured_adc_voltage * dev->divider_ratio;
    
    // 2. Вычисляем разницу относительно нулевой точки и делим на чувствительность
    float current = (sensor_voltage - dev->zero_voltage) / dev->sensitivity;
    
    // 3. Отсекаем мелкий шум в районе нуля
    if (fabsf(current) < dev->deadband) {
        return 0.0f;
    }
    
    return current;
}
