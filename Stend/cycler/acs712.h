#ifndef ACS712_H
#define ACS712_H

#include <stdint.h>

// Чувствительность для версии на 20А составляет 100 мВ/А (0.1 В/А)
#define ACS712_20A_SENSITIVITY  0.200f 

typedef struct {
    float zero_voltage;      // Напряжение на выходе датчика при токе 0 А (обычно ~2.5 В)
    float sensitivity;       // Чувствительность (В/А)
    float divider_ratio;     // Коэффициент делителя напряжения перед АЦП (1.0 если делителя нет)
    float deadband;          // Зона нечувствительности в амперах для фильтрации шума (например, 0.05 А)
} ACS712_Handle_t;

// Инициализация структуры датчика
void ACS712_Init(ACS712_Handle_t *dev, float vcc_supply, float divider_ratio, float deadband);

// Калибровка нуля (вызывать строго при отсутствии тока в цепи!)
void ACS712_CalibrateZero(ACS712_Handle_t *dev, float measured_adc_voltage);

// Расчет тока по измеренному напряжению на ножке АЦП
float ACS712_GetCurrent(const ACS712_Handle_t *dev, float measured_adc_voltage);

#endif // ACS712_H
