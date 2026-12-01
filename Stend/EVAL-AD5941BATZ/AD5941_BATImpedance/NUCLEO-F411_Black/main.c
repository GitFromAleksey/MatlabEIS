/*

Copyright (c) 2017-2019 Analog Devices, Inc. All Rights Reserved.

This software is proprietary to Analog Devices, Inc. and its licensors.
By using this software you agree to the terms of the associated
Analog Devices Software License Agreement.

*/
#include "stdio.h"
#include "AD5940.h"
#include "stm32f4xx_hal.h"
#include "cli.h"
#include "adc.h"
#include "ina3221.h"

typedef enum
{
  WM_INIT       = 0,
  WM_RELAX      = 1,
  WM_CALIB_ON   = 2,
  WM_EIS_ON     = 3,
  WM_CHARGE     = 4,
  WM_DISCHARGE  = 5,
  WM_SIZE
} work_mode_t;

const char* WorkModeStr[WM_SIZE] = 
{
  "WM_INIT",
  "WM_RELAX",
  "WM_CALIB_ON",
  "WM_EIS_ON",
  "WM_CHARGE",
  "WM_DISCHARGE"
};

typedef struct
{
  work_mode_t work_mode;
  float current;
  float voltage;
  float power;
  float shunt_volt;
  float hi_voltage;
  float lo_voltage;
  float min_chrg_current;
} actual_data_t;

#define HI_VOLTAGE_DEFAULT    4.2f
#define LO_VOLTAGE_DEFAULT    3.2f
#define MIN_CHRG_CURRENT      0.005f

volatile actual_data_t ActualData;

INA3221_Handle_t ina3221;
INA3221_ChannelData_t ch1_data;

/* Functions that used to initialize MCU platform */
uint32_t MCUPlatformInit(void *pCfg);

void AD5940_Main_Init(void);
void AD5940_Main_Calib(void);
void AD5940_Main_BatMeasure(void);
void AD5940_Main(void);

// функции управления дискретными синалами
void BattEisSwitch(bool on);
void ChargeLoadSwitch(bool on);
// --- Таблица всех доступных команд ---
static void CmdStatus(int argc, char *argv[]);
static void CmdAD5940_Main_Init(int argc, char *argv[]);
static void CmdAD5940_Main_Calib(int argc, char *argv[]);
static void CmdAD5940_Main_BatMeasure(int argc, char *argv[]);

static void CmdStm32_BattEisOn(int argc, char *argv[]);
static void CmdStm32_BattEisOff(int argc, char *argv[]);
static void CmdStm32_ChargeOn(int argc, char *argv[]);
static void CmdStm32_LoadOn(int argc, char *argv[]);

cli_command_t CliCmdTable[] = {
//    {"led",    "Control LED: led <on|off>",     cmd_led},
    {"status", "Get system uptime and state", CmdStatus},
    {"adinit", "", CmdAD5940_Main_Init},
    {"calib", "",  CmdAD5940_Main_Calib},
    {"bateis", "", CmdAD5940_Main_BatMeasure},
    {"eison", "switch battery relay to eis", CmdStm32_BattEisOn},
    {"eisoff", "switch battery relay to charge or load", CmdStm32_BattEisOff},
    {"charge", "switch relay to charge", CmdStm32_ChargeOn},
    {"load", "switch relay to load", CmdStm32_LoadOn}

};
#define CLI_COMMANDS_SIZE (sizeof(CliCmdTable) / sizeof(cli_command_t))

#define DELAY   (uint32_t)5000u
void INA3221_Config(void);
void INA3221_Routine(void);
void PrintVoltage(void);


int main(void)
{
  memset((void*)&ActualData, 0, sizeof(actual_data_t));
  ActualData.work_mode = WM_INIT;
  ActualData.hi_voltage = HI_VOLTAGE_DEFAULT;
  ActualData.lo_voltage = LO_VOLTAGE_DEFAULT;
  ActualData.min_chrg_current = MIN_CHRG_CURRENT;

  MCUPlatformInit(0);
  
  HAL_Delay(100); // Пауза, чтобы AD5941 успела стартовать

  AD5940_MCUResourceInit(0);    /* Initialize resources that AD5940 use, like SPI/GPIO/Interrupt. */
  MX_ADC1_Init();
  INA3221_Config();
  CliInit(CliCmdTable, CLI_COMMANDS_SIZE);
  printf("Hello AD5940-Build Time:%s\n",__TIME__);

  AD5940_Main_Init();

  while(1)
  {
    cli_process();
    PrintVoltage();
    INA3221_Routine();
    
    switch(ActualData.work_mode)
    {
      case WM_CHARGE:
        if(ActualData.voltage > ActualData.hi_voltage)
        {
          CmdStm32_BattEisOn(0, NULL);
          uart_send_str("Charge off by lo voltage\r\n");
        }
        if(fabs(ActualData.current) < ActualData.min_chrg_current)
        {
          CmdStm32_BattEisOn(0, NULL);
          uart_send_str("Charge off by lo current\r\n");
        }
        break;
      case WM_DISCHARGE:
        if(ActualData.voltage < ActualData.lo_voltage)
        {
          CmdStm32_BattEisOn(0, NULL);
          uart_send_str("DisCharge off by lo voltage\r\n");
        }
        break;
      default:
        break;
    }

  }

//  AD5940_Main();
}

#define DEBUG_UART                         USART2
#define DEBUG_UART_IRQN                    USART2_IRQn
#define DEBUGUART_CLK_ENABLE()             __HAL_RCC_USART2_CLK_ENABLE()
#define DEBUGUART_GPIO_CLK_ENABLE()        __HAL_RCC_GPIOA_CLK_ENABLE()

/* Definition for AD5940 Pins */
#define DEBUGUART_TX_PIN                   GPIO_PIN_2
#define DEBUGUART_TX_GPIO_PORT             GPIOA
#define DEBUGUART_TX_AF                    GPIO_AF7_USART2

#define DEBUGUART_RX_PIN                   GPIO_PIN_3
#define DEBUGUART_RX_GPIO_PORT             GPIOA
#define DEBUGUART_RX_AF                    GPIO_AF7_USART2

UART_HandleTypeDef UartHandle;

void Error_Handler(void){
  while(1);
}
/**
  * @brief SPI MSP Initialization 
  *        This function configures the hardware resources used in this example: 
  *           - Peripheral's clock enable
  *           - Peripheral's GPIO Configuration  
  * @param husart: SPI handle pointer
  * @retval None
  */
void HAL_UART_MspInit(UART_HandleTypeDef *husart)
{
  GPIO_InitTypeDef  GPIO_InitStruct;

  if(husart->Instance == DEBUG_UART)
  {     
    /*##-1- Enable peripherals and GPIO Clocks #################################*/
    /* Enable GPIO TX/RX clock */
    DEBUGUART_GPIO_CLK_ENABLE();
    /* Enable UART clock */
    DEBUGUART_CLK_ENABLE();
    
    /*##-2- Configure peripheral GPIO ##########################################*/  
    /* UART TX GPIO pin configuration  */
    GPIO_InitStruct.Pin       = DEBUGUART_TX_PIN;
    GPIO_InitStruct.Mode      = GPIO_MODE_AF_PP;
    GPIO_InitStruct.Pull      = GPIO_PULLUP;
    GPIO_InitStruct.Speed     = GPIO_SPEED_FREQ_VERY_HIGH;
    GPIO_InitStruct.Alternate = DEBUGUART_TX_AF;
    HAL_GPIO_Init(DEBUGUART_TX_GPIO_PORT, &GPIO_InitStruct);

    /* UART RX GPIO pin configuration  */
    GPIO_InitStruct.Pin = DEBUGUART_RX_PIN;
    GPIO_InitStruct.Mode      = GPIO_MODE_AF_PP;
    GPIO_InitStruct.Alternate = DEBUGUART_RX_AF;
    HAL_GPIO_Init(DEBUGUART_RX_GPIO_PORT, &GPIO_InitStruct);
  }
}

/**
  * @brief System Clock Configuration
  * @retval None
  */
void SystemClock_Config(void)
{
  RCC_OscInitTypeDef RCC_OscInitStruct = {0};
  RCC_ClkInitTypeDef RCC_ClkInitStruct = {0};

  /** Configure the main internal regulator output voltage 
  */
  __HAL_RCC_PWR_CLK_ENABLE();
  __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE1);
  /** Initializes the CPU, AHB and APB busses clocks 
  */
  RCC_OscInitStruct.OscillatorType = RCC_OSCILLATORTYPE_HSI;
  RCC_OscInitStruct.HSIState = RCC_HSI_ON;
  RCC_OscInitStruct.HSICalibrationValue = RCC_HSICALIBRATION_DEFAULT;
  RCC_OscInitStruct.PLL.PLLState = RCC_PLL_ON;
  RCC_OscInitStruct.PLL.PLLSource = RCC_PLLSOURCE_HSI;
  RCC_OscInitStruct.PLL.PLLM = 8;
  RCC_OscInitStruct.PLL.PLLN = 100;
  RCC_OscInitStruct.PLL.PLLP = RCC_PLLP_DIV2;
  RCC_OscInitStruct.PLL.PLLQ = 4;
  if (HAL_RCC_OscConfig(&RCC_OscInitStruct) != HAL_OK)
  {
    Error_Handler();
  }
  /** Initializes the CPU, AHB and APB busses clocks 
  */
  RCC_ClkInitStruct.ClockType = RCC_CLOCKTYPE_HCLK|RCC_CLOCKTYPE_SYSCLK
                              |RCC_CLOCKTYPE_PCLK1|RCC_CLOCKTYPE_PCLK2;
  RCC_ClkInitStruct.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
  RCC_ClkInitStruct.AHBCLKDivider = RCC_SYSCLK_DIV1;
  RCC_ClkInitStruct.APB1CLKDivider = RCC_HCLK_DIV2;
  RCC_ClkInitStruct.APB2CLKDivider = RCC_HCLK_DIV1;

  if (HAL_RCC_ClockConfig(&RCC_ClkInitStruct, FLASH_LATENCY_3) != HAL_OK)
  {
    Error_Handler();
  }
}

uint32_t MCUPlatformInit(void *pCfg)
{
  HAL_Init();
  SystemClock_Config();
  HAL_Init();
  /* Init UART */  
  UartHandle.Instance        = DEBUG_UART;

  UartHandle.Init.BaudRate   = 230400;
  UartHandle.Init.WordLength = UART_WORDLENGTH_8B;
  UartHandle.Init.StopBits   = UART_STOPBITS_1;
  UartHandle.Init.Parity     = UART_PARITY_NONE;
  UartHandle.Init.HwFlowCtl  = UART_HWCONTROL_NONE;
  UartHandle.Init.Mode       = UART_MODE_TX_RX;
  UartHandle.Init.OverSampling = UART_OVERSAMPLING_16;
  if(HAL_UART_Init(&UartHandle) != HAL_OK)
  {
    /* Initialization Error */
    return 0;
  }
  __HAL_UART_ENABLE_IT(&UartHandle, UART_IT_RXNE);
  HAL_NVIC_EnableIRQ(DEBUG_UART_IRQN);
  return 1;
}

void USART2_IRQHandler(void)
{
  //void UARTCmd_Process(char);
  volatile char c;
  if (__HAL_UART_GET_FLAG(&UartHandle, UART_FLAG_RXNE))
  {
    c = USART2->DR;
    //UARTCmd_Process(c);
    cli_rx_char(c);
  }
}

void uart_send_str(const char *str)
{
  printf("%s", str);
}

#include "stdio.h"
#ifdef __ICCARM__
int putchar(int c)
#else
int fputc(int c, FILE *f)
#endif
{
  uint8_t t = c;
  HAL_UART_Transmit(&UartHandle, &t, 1, 1000);
  return c;
}
// ----------------------------------------------------------------------------
static void CmdStatus(int argc, char *argv[]) {
    char msg[64];
    // Пример форматированного вывода (можно подставить HAL_GetTick())
    snprintf(msg, sizeof(msg), "System OK. Args count: %d\r\n", argc);
    uart_send_str(msg);
}
// ----------------------------------------------------------------------------
static void CmdAD5940_Main_Init(int argc, char *argv[])
{
  uart_send_str("AD5940_Main_Init\r\n");
  ActualData.work_mode = WM_INIT;
  AD5940_Main_Init();
}
// ----------------------------------------------------------------------------
static void CmdAD5940_Main_Calib(int argc, char *argv[])
{
  uart_send_str("CalibStart\r\n");
  ActualData.work_mode = WM_CALIB_ON;
  AD5940_Main_Calib();
  uart_send_str("CalibStop\r\n");
  ActualData.work_mode = WM_RELAX;
}
// ----------------------------------------------------------------------------
static void CmdAD5940_Main_BatMeasure(int argc, char *argv[])
{
  uart_send_str("BatMeasureStart\r\n");
  ActualData.work_mode = WM_EIS_ON;
  AD5940_Main_BatMeasure();
  uart_send_str("BatMeasureStop\r\n");
  ActualData.work_mode = WM_RELAX;
}
// ----------------------------------------------------------------------------
static void CmdStm32_BattEisOn(int argc, char *argv[])
{
  uart_send_str("CmdStm32_BattEisOn\r\n");
  BattEisSwitch(true);
  ActualData.work_mode = WM_RELAX;
}
static void CmdStm32_BattEisOff(int argc, char *argv[])
{
  uart_send_str("CmdStm32_BattEisOff\r\n");
  BattEisSwitch(false);
}
static void CmdStm32_ChargeOn(int argc, char *argv[])
{
  uart_send_str("CmdStm32_ChargeOn\r\n");
 
  BattEisSwitch(false);
  HAL_Delay(100);
  ChargeLoadSwitch(true);
  ActualData.work_mode = WM_CHARGE;
}
static void CmdStm32_LoadOn(int argc, char *argv[])
{
  uart_send_str("CmdStm32_LoadOn\r\n");
  BattEisSwitch(false);
  ChargeLoadSwitch(false);
  ActualData.work_mode = WM_DISCHARGE;
}
// ----------------------------------------------------------------------------
void PrintVoltage(void)
{
  static uint32_t time = 0;
  char msg[500];

  ActualData.voltage = Get_Battery_Voltage();

  if( (HAL_GetTick() - time) < DELAY )
    return;
  time = HAL_GetTick();

  // Пример форматированного вывода (можно подставить HAL_GetTick())
//  snprintf(msg, sizeof(msg), "Voltage: %.3f\r\n", ActualData.voltage);
//  uart_send_str(msg);
    int i = (int)ActualData.work_mode;
    snprintf(msg, sizeof(msg), 
              "WorkMode: %s, bat_volt: %.3f, bat_cur: %.3f, power: %.3f, hi_volt: %.3f, lo_volt: %.3f, min_chrg_cur: %.3f\r\n", 
                    WorkModeStr[ActualData.work_mode],
                    ActualData.voltage,
                    ActualData.current,
                    ActualData.power,
                    ActualData.hi_voltage,
                    ActualData.lo_voltage,
                    ActualData.min_chrg_current
    );

    uart_send_str(msg);
  
}
// ----------------------------------------------------------------------------
void INA3221_Config(void)
{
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
}
// ----------------------------------------------------------------------------
void INA3221_Routine(void)
{
//  static uint32_t time = 0;
//  char msg[100];

  if (INA3221_ReadChannelAll(&ina3221, INA3221_CH1, &ch1_data) == HAL_OK)
  {
    ActualData.shunt_volt = ch1_data.shunt_voltage_mv;
    ActualData.current    = ch1_data.current_a;
    ActualData.power      = ch1_data.power_w;
  }

//  if( (HAL_GetTick() - time) < DELAY )
//    return;
//  time = HAL_GetTick();

//  if (INA3221_ReadChannelAll(&ina3221, INA3221_CH1, &ch1_data) == HAL_OK) {
//      // Доступны значения:
//      snprintf(msg, sizeof(msg), "bus_volt: %.3f; shunt_volt: %.3f; current: %.3f; power: %.3f\r\n",
//       ch1_data.bus_voltage_v,    //— напряжение, В
//       ch1_data.shunt_voltage_mv, //— падение на шунте, мВ
//       ch1_data.current_a,        //— ток (со знаком +/-), А
//       ch1_data.power_w          //— мощность, Вт
//       );
//    uart_send_str(msg);
//  }
}
// ----------------------------------------------------------------------------
/**
  * @brief  This function handles SysTick Handler.
  * @param  None
  * @retval None
  */
void SysTick_Handler(void)
{
  HAL_IncTick();
}

void HardFault_Handler(void)
{
  printf("HardFault_Handler\n");
}