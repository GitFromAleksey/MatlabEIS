#ifndef INA3221_H
#define INA3221_H

#ifdef __cplusplus
extern "C" {
#endif

#include "stm32f4xx_hal.h"
#include <stdbool.h>
#include <stdint.h>

/* 7-битный адрес при A0 -> GND (0x40). Для HAL сдвигаем влево на 1 бит */
#define INA3221_I2C_ADDR_GND        (0x40U << 1)

/* Ожидаемые идентификаторы Texas Instruments INA3221 */
#define INA3221_MANUFACTURER_ID_VAL 0x5449U  /* "TI" */
#define INA3221_DIE_ID_VAL          0x3220U  /* INA3221 */

/* Номера каналов */
typedef enum {
    INA3221_CH1 = 0,
    INA3221_CH2 = 1,
    INA3221_CH3 = 2
} INA3221_Channel_t;

/* Количество выборок для аппаратного усреднения (биты AVG[2:0] регистра Configuration) */
typedef enum {
    INA3221_AVG_1    = 0x00, /* 1 выборка (без усреднения) */
    INA3221_AVG_4    = 0x01, /* 4 выборки */
    INA3221_AVG_16   = 0x02, /* 16 выборок */
    INA3221_AVG_64   = 0x03, /* 64 выборки */
    INA3221_AVG_128  = 0x04, /* 128 выборок */
    INA3221_AVG_256  = 0x05, /* 256 выборок */
    INA3221_AVG_512  = 0x06, /* 512 выборок */
    INA3221_AVG_1024 = 0x07  /* 1024 выборки */
} INA3221_Averaging_t;

/* Структура конфигурации датчика */
typedef struct {
    uint8_t             i2c_addr;       /* Адрес устройства (INA3221_I2C_ADDR_GND) */
    uint32_t            i2c_clock_hz;   /* Частота I2C: 100000 или 400000 Гц */
    INA3221_Averaging_t averaging;      /* Настройка усреднения выборок */
    float               shunt_mohm[3];  /* Сопротивление шунтов каналов 1..3 в мОм */
    bool                ch_enable[3];   /* Включение каналов 1..3 */
} INA3221_Config_t;

/* Дескриптор устройства */
typedef struct {
    I2C_HandleTypeDef   hi2c;           /* Внутренний хендл HAL I2C3 */
    INA3221_Config_t    config;         /* Текущая конфигурация */
} INA3221_Handle_t;

/* Структура с результатами измерений одного канала */
typedef struct {
    float bus_voltage_v;     /* Напряжение на шине (Vbus), В */
    float shunt_voltage_mv;  /* Падение напряжения на шунте, мВ */
    float current_a;         /* Ток канала (со знаком), А */
    float power_w;           /* Мощность, Вт */
} INA3221_ChannelData_t;

/* Основные функции драйвера */
HAL_StatusTypeDef INA3221_Init(INA3221_Handle_t *dev, const INA3221_Config_t *config);
HAL_StatusTypeDef INA3221_CheckID(INA3221_Handle_t *dev);
HAL_StatusTypeDef INA3221_SetAveraging(INA3221_Handle_t *dev, INA3221_Averaging_t avg);

/* Функции чтения измерений */
HAL_StatusTypeDef INA3221_ReadBusVoltage(INA3221_Handle_t *dev, INA3221_Channel_t ch, float *voltage_v);
HAL_StatusTypeDef INA3221_ReadShuntVoltage(INA3221_Handle_t *dev, INA3221_Channel_t ch, float *shunt_mv);
HAL_StatusTypeDef INA3221_ReadCurrent(INA3221_Handle_t *dev, INA3221_Channel_t ch, float *current_a);
HAL_StatusTypeDef INA3221_ReadChannelAll(INA3221_Handle_t *dev, INA3221_Channel_t ch, INA3221_ChannelData_t *data);

#ifdef __cplusplus
}
#endif

#endif /* INA3221_H */


/*
### 3. Пример использования в `main.c`

```c
#include "stm32f4xx_hal.h"
#include "ina3221.h"

INA3221_Handle_t ina3221;
INA3221_ChannelData_t ch1_data;

int main(void)
{
    HAL_Init();
    // SystemClock_Config(); — ваша функция настройки тактирования (HSI/HSE + PLL) 

    INA3221_Config_t ina_cfg = {
        .i2c_addr     = INA3221_I2C_ADDR_GND,   // A0 -> GND (0x40) 
        .i2c_clock_hz = 100000U,                // 100 кГц (можно поставить 400000U) 
        .averaging    = INA3221_AVG_16,         // Усреднение по 16 выборкам 
        .shunt_mohm   = {100.0f, 100.0f, 100.0f}, // Шунты 100 мОм на всех каналах 
        .ch_enable    = {true, true, true}      // Все 3 канала включены 
    };

    if (INA3221_Init(&ina3221, &ina_cfg) != HAL_OK) {
        // Ошибка инициализации: датчик не найден или не совпал Chip ID 
        while (1) {
        }
    }

    while (1) {
        if (INA3221_ReadChannelAll(&ina3221, INA3221_CH1, &ch1_data) == HAL_OK) {
            // Доступны значения:
             * ch1_data.bus_voltage_v    — напряжение, В
             * ch1_data.shunt_voltage_mv — падение на шунте, мВ
             * ch1_data.current_a        — ток (со знаком +/-), А
             * ch1_data.power_w          — мощность, Вт
             
        }

        HAL_Delay(500);
    }
}
*/