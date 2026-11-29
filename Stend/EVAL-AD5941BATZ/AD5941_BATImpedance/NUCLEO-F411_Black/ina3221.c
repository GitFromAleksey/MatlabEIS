#include "ina3221.h"

/* Карта регистров INA3221 */
#define INA3221_REG_CONFIG          0x00U
#define INA3221_REG_CH1_SHUNT_V     0x01U
#define INA3221_REG_CH1_BUS_V       0x02U
#define INA3221_REG_CH2_SHUNT_V     0x03U
#define INA3221_REG_CH2_BUS_V       0x04U
#define INA3221_REG_CH3_SHUNT_V     0x05U
#define INA3221_REG_CH3_BUS_V       0x06U
#define INA3221_REG_MANUFACTURER_ID 0xFEU
#define INA3221_REG_DIE_ID          0xFFU

/* Битовые маски регистра Configuration (0x00) */
#define INA3221_CFG_RST             (1U << 15)
#define INA3221_CFG_CH1_EN          (1U << 14)
#define INA3221_CFG_CH2_EN          (1U << 13)
#define INA3221_CFG_CH3_EN          (1U << 12)
#define INA3221_CFG_AVG_SHIFT       9U
#define INA3221_CFG_AVG_MASK        (0x07U << INA3221_CFG_AVG_SHIFT)

/* Время преобразования по умолчанию: 1.1 мс (код 0x04) для шины и шунта, режим: Shunt & Bus Continuous (0x07) */
#define INA3221_CFG_VBUSCT_1_1MS    (0x04U << 6)
#define INA3221_CFG_VSHCT_1_1MS     (0x04U << 3)
#define INA3221_CFG_MODE_CONT       0x07U

/* Вес младшего разряда (LSB) по даташиту TI */
#define INA3221_BUS_LSB_V           0.008f   /* 8 мВ на бит (сдвиг на 3 бита вправо) */
#define INA3221_SHUNT_LSB_MV        0.040f   /* 40 мкВ = 0.04 мВ на бит (сдвиг на 3 бита вправо) */

#define INA3221_I2C_TIMEOUT_MS      100U

/* Приватные функции работы с регистрами и периферией */
static HAL_StatusTypeDef INA3221_HardwareI2C3_Init(INA3221_Handle_t *dev, uint32_t clock_speed);
static HAL_StatusTypeDef INA3221_WriteReg(INA3221_Handle_t *dev, uint8_t reg, uint16_t value);
static HAL_StatusTypeDef INA3221_ReadReg(INA3221_Handle_t *dev, uint8_t reg, uint16_t *value);

/**
 * @brief Инициализация GPIO (PA8, PB4), периферии I2C3 и настройка датчика INA3221
 */
HAL_StatusTypeDef INA3221_Init(INA3221_Handle_t *dev, const INA3221_Config_t *config)
{
    if (dev == NULL || config == NULL) {
        return HAL_ERROR;
    }

    dev->config = *config;

    /* 1. Аппаратная инициализация выводов PA8 (SCL), PB4 (SDA) и блока I2C3 */
    HAL_StatusTypeDef status = INA3221_HardwareI2C3_Init(dev, dev->config.i2c_clock_hz);
    if (status != HAL_OK) {
        return status;
    }

    /* 2. Проверка наличия устройства на шине */
    status = HAL_I2C_IsDeviceReady(&dev->hi2c, dev->config.i2c_addr, 3, INA3221_I2C_TIMEOUT_MS);
    if (status != HAL_OK) {
        return status;
    }

    /* 3. Проверка Manufacturer ID и Die ID */
    status = INA3221_CheckID(dev);
    if (status != HAL_OK) {
        return status;
    }

    /* 4. Программный сброс датчика */
    status = INA3221_WriteReg(dev, INA3221_REG_CONFIG, INA3221_CFG_RST);
    if (status != HAL_OK) {
        return status;
    }
    HAL_Delay(2);

    /* 5. Формирование слова конфигурации */
    uint16_t cfg_reg = INA3221_CFG_VBUSCT_1_1MS | INA3221_CFG_VSHCT_1_1MS | INA3221_CFG_MODE_CONT;

    if (dev->config.ch_enable[INA3221_CH1]) cfg_reg |= INA3221_CFG_CH1_EN;
    if (dev->config.ch_enable[INA3221_CH2]) cfg_reg |= INA3221_CFG_CH2_EN;
    if (dev->config.ch_enable[INA3221_CH3]) cfg_reg |= INA3221_CFG_CH3_EN;

    cfg_reg |= ((uint16_t)(dev->config.averaging & 0x07U) << INA3221_CFG_AVG_SHIFT);

    return INA3221_WriteReg(dev, INA3221_REG_CONFIG, cfg_reg);
}

/**
 * @brief Проверка идентификаторов производителя (0x5449) и микросхемы (0x3220)
 */
HAL_StatusTypeDef INA3221_CheckID(INA3221_Handle_t *dev)
{
    uint16_t man_id = 0;
    uint16_t die_id = 0;
    HAL_StatusTypeDef status;

    status = INA3221_ReadReg(dev, INA3221_REG_MANUFACTURER_ID, &man_id);
    if (status != HAL_OK) {
        return status;
    }

    status = INA3221_ReadReg(dev, INA3221_REG_DIE_ID, &die_id);
    if (status != HAL_OK) {
        return status;
    }

    if (man_id != INA3221_MANUFACTURER_ID_VAL || die_id != INA3221_DIE_ID_VAL) {
        return HAL_ERROR;
    }

    return HAL_OK;
}

/**
 * @brief Изменение количества выборок усреднения на лету
 */
HAL_StatusTypeDef INA3221_SetAveraging(INA3221_Handle_t *dev, INA3221_Averaging_t avg)
{
    uint16_t cfg_reg = 0;
    HAL_StatusTypeDef status = INA3221_ReadReg(dev, INA3221_REG_CONFIG, &cfg_reg);
    if (status != HAL_OK) {
        return status;
    }

    cfg_reg &= ~INA3221_CFG_AVG_MASK;
    cfg_reg |= ((uint16_t)(avg & 0x07U) << INA3221_CFG_AVG_SHIFT);
    dev->config.averaging = avg;

    return INA3221_WriteReg(dev, INA3221_REG_CONFIG, cfg_reg);
}

/**
 * @brief Чтение напряжения на шине (Vbus) выбранного канала в Вольтах
 */
HAL_StatusTypeDef INA3221_ReadBusVoltage(INA3221_Handle_t *dev, INA3221_Channel_t ch, float *voltage_v)
{
    if (dev == NULL || voltage_v == NULL || ch > INA3221_CH3) {
        return HAL_ERROR;
    }

    uint8_t reg = INA3221_REG_CH1_BUS_V + (uint8_t)(ch * 2U);
    uint16_t raw = 0;

    HAL_StatusTypeDef status = INA3221_ReadReg(dev, reg, &raw);
    if (status != HAL_OK) {
        return status;
    }

    /* Биты [15:3] содержат знаковое значение (13 бит), биты [2:0] не используются */
    int16_t signed_val = ((int16_t)raw) >> 3;
    *voltage_v = (float)signed_val * INA3221_BUS_LSB_V;

    return HAL_OK;
}

/**
 * @brief Чтение падения напряжения на шунте выбранного канала в милливольтах
 */
HAL_StatusTypeDef INA3221_ReadShuntVoltage(INA3221_Handle_t *dev, INA3221_Channel_t ch, float *shunt_mv)
{
    if (dev == NULL || shunt_mv == NULL || ch > INA3221_CH3) {
        return HAL_ERROR;
    }

    uint8_t reg = INA3221_REG_CH1_SHUNT_V + (uint8_t)(ch * 2U);
    uint16_t raw = 0;

    HAL_StatusTypeDef status = INA3221_ReadReg(dev, reg, &raw);
    if (status != HAL_OK) {
        return status;
    }

    /* Арифметический сдвиг вправо на 3 бита сохраняет знак (дополнительный код) */
    int16_t signed_val = ((int16_t)raw) >> 3;
    *shunt_mv = (float)signed_val * INA3221_SHUNT_LSB_MV;

    return HAL_OK;
}

/**
 * @brief Расчёт тока выбранного канала в Амперах (положительный или отрицательный)
 */
HAL_StatusTypeDef INA3221_ReadCurrent(INA3221_Handle_t *dev, INA3221_Channel_t ch, float *current_a)
{
    if (dev == NULL || current_a == NULL || ch > INA3221_CH3) {
        return HAL_ERROR;
    }

    if (dev->config.shunt_mohm[ch] <= 0.0f) {
        return HAL_ERROR;
    }

    float shunt_mv = 0.0f;
    HAL_StatusTypeDef status = INA3221_ReadShuntVoltage(dev, ch, &shunt_mv);
    if (status != HAL_OK) {
        return status;
    }

    /* I (А) = U_shunt (мВ) / R_shunt (мОм) */
    *current_a = shunt_mv / dev->config.shunt_mohm[ch];

    return HAL_OK;
}

/**
 * @brief Чтение всех параметров канала (напряжение, падение на шунте, ток, мощность)
 */
HAL_StatusTypeDef INA3221_ReadChannelAll(INA3221_Handle_t *dev, INA3221_Channel_t ch, INA3221_ChannelData_t *data)
{
    if (dev == NULL || data == NULL || ch > INA3221_CH3) {
        return HAL_ERROR;
    }

    if (dev->config.shunt_mohm[ch] <= 0.0f) {
        return HAL_ERROR;
    }

    HAL_StatusTypeDef status = INA3221_ReadBusVoltage(dev, ch, &data->bus_voltage_v);
    if (status != HAL_OK) {
        return status;
    }

    status = INA3221_ReadShuntVoltage(dev, ch, &data->shunt_voltage_mv);
    if (status != HAL_OK) {
        return status;
    }

    data->current_a = data->shunt_voltage_mv / dev->config.shunt_mohm[ch];
    data->power_w   = data->bus_voltage_v * data->current_a;

    return HAL_OK;
}

/* ============================================================================
 * Приватные функции инициализации периферии и обмена по I2C
 * ============================================================================ */

static HAL_StatusTypeDef INA3221_HardwareI2C3_Init(INA3221_Handle_t *dev, uint32_t clock_speed)
{
    GPIO_InitTypeDef GPIO_InitStruct = {0};

    /* Включаем тактирование портов A и B (PB4 после сброса занят под NJTRST, но на F4 это не мешает AF9) */
    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();

    /* Настройка PA8 -> I2C3_SCL (Alternate Function AF4, Open-Drain) */
    GPIO_InitStruct.Pin       = GPIO_PIN_8;
    GPIO_InitStruct.Mode      = GPIO_MODE_AF_OD;
    GPIO_InitStruct.Pull      = GPIO_PULLUP;
    GPIO_InitStruct.Speed     = GPIO_SPEED_FREQ_VERY_HIGH;
    GPIO_InitStruct.Alternate = GPIO_AF4_I2C3;
    HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);

    /* Настройка PB4 -> I2C3_SDA (Alternate Function AF9, Open-Drain) */
    GPIO_InitStruct.Pin       = GPIO_PIN_4;
    GPIO_InitStruct.Mode      = GPIO_MODE_AF_OD;
    GPIO_InitStruct.Pull      = GPIO_PULLUP;
    GPIO_InitStruct.Speed     = GPIO_SPEED_FREQ_VERY_HIGH;
    GPIO_InitStruct.Alternate = GPIO_AF9_I2C3;
    HAL_GPIO_Init(GPIOB, &GPIO_InitStruct);

    /* Включаем тактирование блока I2C3 и выполняем его сброс */
    __HAL_RCC_I2C3_CLK_ENABLE();
    __HAL_RCC_I2C3_FORCE_RESET();
    __HAL_RCC_I2C3_RELEASE_RESET();

    /* Конфигурация I2C3 */
    dev->hi2c.Instance             = I2C3;
    dev->hi2c.Init.ClockSpeed      = (clock_speed > 0U) ? clock_speed : 100000U;
    dev->hi2c.Init.DutyCycle       = I2C_DUTYCYCLE_2;
    dev->hi2c.Init.OwnAddress1     = 0;
    dev->hi2c.Init.AddressingMode  = I2C_ADDRESSINGMODE_7BIT;
    dev->hi2c.Init.DualAddressMode = I2C_DUALADDRESS_DISABLE;
    dev->hi2c.Init.OwnAddress2     = 0;
    dev->hi2c.Init.GeneralCallMode = I2C_GENERALCALL_DISABLE;
    dev->hi2c.Init.NoStretchMode   = I2C_NOSTRETCH_DISABLE;

    return HAL_I2C_Init(&dev->hi2c);
}

static HAL_StatusTypeDef INA3221_WriteReg(INA3221_Handle_t *dev, uint8_t reg, uint16_t value)
{
    uint8_t buf[2];
    /* INA3221 использует порядок байт Big-Endian (старший байт передаётся первым) */
    buf[0] = (uint8_t)((value >> 8) & 0xFFU);
    buf[1] = (uint8_t)(value & 0xFFU);

    return HAL_I2C_Mem_Write(&dev->hi2c,
                             dev->config.i2c_addr,
                             reg,
                             I2C_MEMADD_SIZE_8BIT,
                             buf,
                             2U,
                             INA3221_I2C_TIMEOUT_MS);
}

static HAL_StatusTypeDef INA3221_ReadReg(INA3221_Handle_t *dev, uint8_t reg, uint16_t *value)
{
	uint8_t buf[2] = {0};
	HAL_StatusTypeDef status = HAL_I2C_Mem_Read(&dev->hi2c,
	dev->config.i2c_addr,
	reg,
	I2C_MEMADD_SIZE_8BIT,
	buf,
	2U,
	INA3221_I2C_TIMEOUT_MS);
	if (status == HAL_OK) {
	*value = ((uint16_t)buf[0] << 8) | (uint16_t)buf[1];
	}
	return status;
}
