// Управление системой тестирования аккумуляторов

// библиотека для хранения констант в программной памяти
#include <stdio.h>
#include <stdint.h>
#include <avr/pgmspace.h>
#include "adc.h"
#include "acs712.h"

FILE serial_stdout;

typedef uint32_t millis_t;
typedef uint32_t seconds_t;

typedef enum
{
  BATT_STATE_INIT             = 0,  // Состояние 0 = инициализация системы
  BATT_STATE_CHARGE           = 1,  // Состояние 1 = заряд батареи
  BATT_STATE_CHARGE_IN_CYCLE  = 2,  // Состояние 2 = разряд батареи в цикле
  BATT_STATE_CHARGE_RELAX     = 3,  // Состояние 3 = выдержка перед измерением напряжения на батарее (разряд)
  BATT_STATE_DISCHARGE_RELAX  = 5,  // Состояние 5 = выдержка перед измерением напряжения на батарее (заряд)
  BATT_STATE_DISCHARGE_MESUR  = 6,  // Состояние 6 = разряд батареи постоянным током (измерительный)
  BATT_STATE_PRE_DISCHARGE    = 11, // Состояние 11 = разряд батареи постоянным током (предварительный)
  BATT_STATE_CHARGE_2         = 12, // Состояние 12 = заряд батареи
  BATT_STATE_DISCHARGE_FULL   = 13,  // Состояние 13 = разряд батареи постоянным током (после полного заряда)
  BATT_STATE_CALIB

} batt_state_t;

typedef enum
{
  BAT_LION,
  BAT_SODIUM,
  BAT_NMC,
  BAT_TI,
  BAT_FE
} battery_type_t;

typedef struct
{
  uint16_t raw;
  uint16_t filtred;
} adc_signal_t;

typedef struct
{

} pid_regulator_t;

typedef struct
{
  batt_state_t   batt_state; // режим работы батареи
  battery_type_t bat_type;
  uint8_t        bat_num;

// текущие параметры
  float voltage;
  float current;
  float target_current;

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

// параметры калибровки батареи
  // float calib_charged_voltage; // 4.2f
  // float calib_charge_current; // 5000 // Ток заряда 0,5 C = 0,8 A
  // float calib_discharged_voltage; // 3.2f // 512 // Напряжение разряда
  // float calib_disharge_current; // 500 // 1 C = 1,6 A // Ток разряда

  pid_regulator_t PID_Controller;

  void (*batt_connect)(bool conn_disc); // подключение/отключение батареи к схеме
  void (*batt_chrg_disch)(bool chrg_disch); // включение заряда/разряда
  void (*set_pwm)(uint16_t pwm);

} battery_t;
#define ROUTINE_MILLIS    (millis_t)100u

battery_t Battery;

void BatteryInit(battery_t *bat);
void BatteryRoutine(battery_t *bat);

// === КОНСТАНТЫ ===
// Количество батареек
#define Nbatt 3
#define for_all_batteries for (int BattNum = 0; BattNum < Nbatt; BattNum++)

// Начальная выдержка времени
#define StartPause 5

// ПАРАМЕТРЫ ЗАРЯДА-РАЗРЯДА ПРИ ТЕСТИРОВАНИИ

// Ток заряда 0.5C в условных единицах - доли ШИМ
#define ChargeCurrent 41 //20 // 1,6 A = 41

// Длительность порции заряда
#define ChargeLength 300 // 5 минут заряжаем, 1 минуту тестируем напряжение
// Длительность выдержки перед измерением напряжения, с
#define ChargeMeasureLength 30 //60

// Количество циклов, после которых выполняетяс разряд постоянным током
#define MeasureCapacityCycles 50

// Напряжение, до которого ведется заряд, в у.е.
#define ChargedVoltage 4.2f         // 3,2 В = 655, 3,25 В = 666
#define DynamicChargedVoltage 736  // 3,4 В = 700; 3,45 В = 706 // надо добавить Ir = 1,5 A * 0,10..0,20 Ом = 0,15 .. 0,30 В

// Напряжение, до которого ведется разряд, в у.е.
#define DischargedVoltage 4.2f //512         // 2,9 В = 594;  2,5 В = 512
#define DynamicDischargedVoltage 307  // 1,5 В = 450; 2,0 В = 409 // надо вычесть Ir = 5,0 A * 0,10..0,20 Ом = 0,5..1,0 В

// Метод заряда аккумулятора: true = постоянным током с измерительными паузами,
// false = стабилизация напряжения на уровне DynamicChargedVoltage
#define ChargeConstCurrent false

// Условия прекращения работы 
//#define MinChargeLength 600 // Наименьшая длительность заряда, сек // не менее 10 минут
#define MaxChargeCycles 400 // Наибольшее количество циклов полного заряда // не более 100 циклов

#define StartTestCycles 3 // Количество циклов для тестирования емкости аккумулятора при старте 
           
//#define MaxTemperature 1024  // Температура отключения батареи в у.е.

// Drive cycle - уровни тока в у.е. с разрешением в 1 с, ток >0 заряд, <0 разряд
#define DriveCycleLength 600 // Количество элементов в массиве DriveCycle
const PROGMEM uint16_t DriveCycle[DriveCycleLength] = {41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41,41};
//{1,41,41,41,41,41,41,41,41,1,10008,10008,10008,10008,10008,10001,1,1,1,1,1,1,1,1,1,1,1,1,1,1,20,20,20,20,20,20,20,20,20,1,10008,10008,10008,10008,10008,10001,1,1,1,1,1,1,1,1,1,1,1,1,1,1,20,20,20,20,20,20,20,20,20,1,10008,10008,10008,10008,10008,10001,1,1,1,1,1,1,1,1,1,1,1,1,1,1};

   
// максимальный ток 4,8 A = 122 ед

// ПАРАМЕТРЫ ЗАРЯДА-РАЗРЯДА ПРИ КАЛИБРОВКЕ

// Напряжение заряда
#define CalibrChargedVoltage 4.2f //666
// Ток заряда
#define CalibrChargeCurrent 5000 // 0,5 C = 0,8 A
// Напряжение разряда
#define CalibrDischargedVoltage 3.2f // 512
// Ток разряда
#define CalibrDishargeCurrent 500 // 1 C = 1,6 A TODO почему в 11-м режиме заряда применяется тот ток?

// НОЖКИ МК
// разрешение
#define on0 2  // D1
#define on1 4  // D1
#define on2 7  // D1
// направление
#define dis0 8   // D2
#define dis1 9   // D2
#define dis2 10  // D2
// величина ШИМ
#define pwm0 6  // Iin
#define pwm1 5  // Iin
#define pwm2 3  // Iin
// измеренное U
#define U0 A3  // U
#define U1 A4  // U
#define U2 A5  // U
// измеренное I
#define I0 A0  // I
#define I1 A1  // I
#define I2 A2  // I

#define ModePin 12  // TODO разобраться что за пин

adc_channel_t V_Bat0;
adc_channel_t V_Bat1;
adc_channel_t V_Bat2;
adc_channel_t I_Bat0;
adc_channel_t I_Bat1;
adc_channel_t I_Bat2;

adc_channel_t *AdcChannels[] =
{
  &V_Bat0,
  &V_Bat1,
  &V_Bat2,
  &I_Bat0,
  &I_Bat1,
  &I_Bat2
};
#define AdcChannelsSize    sizeof(AdcChannels)/sizeof(adc_channel_t*)

ACS712_Handle_t current_sensor_0;
ACS712_Handle_t current_sensor_1;
ACS712_Handle_t current_sensor_2;

// === ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ ===

// ОПИСАНИЕ АККУМУЛЯТОРОВ
batt_state_t BattState[Nbatt] = { 0 };  // статус батарейки
int dtCounter[Nbatt];                   // Счетчик секунд начиная с 0 в каждом из режимов TODO добавить тип typedef second
int SwitchCounter[Nbatt];               // Счетчиик выдержки времении при переключении
unsigned int ChargeCycles[Nbatt];       // Счетчик циклов полного заряда батареи

bool on[Nbatt];                  // Разрешение на работу батарейки
bool discharge[Nbatt];           // Режим разряда, 0 - заряда
int Ubatt[Nbatt];                // уровни напряжения на батарейках
float UbattFloat[Nbatt];         // уровни напряжения на батарейках
int current[Nbatt];              // мгновенное значение тока (ШИМ 0-255)
uint16_t desiredCurrent[Nbatt];  // желаемое значение тока

// СЛУЖЕБНЫЕ ПЕРЕМЕННЫЕ
unsigned long oldMillis = millis() + 1000;  // время TODO перенести инициализацию в setup() TODO добавить typedef millisecond

#define INIT              "INIT"
#define CHARGE            "CHARGE"
#define CHARGE_IN_CYCLE   "CHARGE_IN_CYCLE"
#define CHARGE_RELAX      "CHARGE_RELAX"
#define DISCHARGE_RELAX   "DISCHARGE_RELAX"
#define DISCHARGE_MESUR   "DISCHARGE_MESUR"
#define PRE_DISCHARGE     "PRE_DISCHARGE"
#define CHARGE_2          "CHARGE_2"
#define DISCHARGE_FULL    "DISCHARGE_FULL"
#define CALIB             "BATT_STATE_CALIB"

const char* BATT_STATE_STR(batt_state_t batt_mode)
{
  const char* ch = "ch";

  switch (batt_mode)
  {
    case BATT_STATE_INIT:             ch = INIT;            break;
    case BATT_STATE_CHARGE:           ch = CHARGE;          break;
    case BATT_STATE_CHARGE_IN_CYCLE:  ch = CHARGE_IN_CYCLE; break;
    case BATT_STATE_CHARGE_RELAX:     ch = CHARGE_RELAX;    break;
    case BATT_STATE_DISCHARGE_RELAX:  ch = DISCHARGE_RELAX; break;
    case BATT_STATE_DISCHARGE_MESUR:  ch = DISCHARGE_MESUR; break;
    case BATT_STATE_PRE_DISCHARGE:    ch = PRE_DISCHARGE;   break;
    case BATT_STATE_CHARGE_2:         ch = CHARGE_2;        break;
    case BATT_STATE_DISCHARGE_FULL:   ch = DISCHARGE_FULL;  break;
    case BATT_STATE_CALIB:            ch = CALIB;           break;
    default:
      ch = "default";
      break;
  }

  return ch;
}

// ИНИЦИАЛИЗАЦИЯ ПОРТОВ
void InitPorts()
{
  // разрешение
  pinMode(on0, OUTPUT);
  pinMode(on1, OUTPUT);
  pinMode(on2, OUTPUT);
  // направление
  pinMode(dis0, OUTPUT);
  pinMode(dis1, OUTPUT);
  pinMode(dis2, OUTPUT);
  // ШИМ
  pinMode(pwm0, OUTPUT);
  pinMode(pwm1, OUTPUT);
  pinMode(pwm2, OUTPUT);
  // измерение напряжений
  pinMode(U0, INPUT);
  pinMode(U1, INPUT);
  pinMode(U2, INPUT);
  // измерение токов
  pinMode(I0, INPUT);
  pinMode(I1, INPUT);
  pinMode(I2, INPUT);

  pinMode(ModePin, INPUT);
  // Внешний источник опорного напряжения
  analogReference(EXTERNAL);  // обязательно подать 5В на ARef и на Vin !!!!!!!
}

// ИЗМЕРЕНИЕ НАПРЯЖЕНИЙ
#define MESURE_PERIOD_MS    (millis_t)100
void MeasureVoltage()
{
  static millis_t mes_period = millis();

  if( (millis() - mes_period) < MESURE_PERIOD_MS)
    return;
  mes_period = millis();

  V_Bat0.raw = analogRead(U0);
  V_Bat1.raw = analogRead(U1);
  V_Bat2.raw = analogRead(U2);
  I_Bat0.raw = analogRead(I0);
  I_Bat1.raw = analogRead(I1);
  I_Bat2.raw = analogRead(I2);

  for(int i = 0; i < AdcChannelsSize; ++i)
  {
    AdcFilter(AdcChannels[i], AdcChannels[i]->raw);
  }
  UbattFloat[0] = AdcToVoltage(V_Bat0.filtred);
  UbattFloat[1] = AdcToVoltage(V_Bat1.filtred);
  UbattFloat[2] = AdcToVoltage(V_Bat2.filtred);

//   // инициализация промежуточной переменной
//   int UbattInt[Nbatt];
//   for_all_batteries {
//     UbattInt[BattNum] = 0;
//   }
//   // многократное измерение
//   for (int i = 0; i < 8; i++) {
//     UbattInt[0] += analogRead(U0);
//     UbattInt[1] += analogRead(U1);
//     UbattInt[2] += analogRead(U2);
//   }
//   // вывод
//   for_all_batteries {
//     Ubatt[BattNum] = (UbattInt[BattNum] >> 3);
//     UbattFloat[BattNum] = AdcToVoltage(Ubatt[BattNum]);
//     // printf("MeasureVoltage:%d\n", (int)(UbattFloat[BattNum]*100));
//   }
}
// void MeasureVoltage()
// {
//   // инициализация промежуточной переменной
//   int UbattInt[Nbatt];
//   for_all_batteries {
//     UbattInt[BattNum] = 0;
//   }
//   // многократное измерение
//   for (int i = 0; i < 8; i++) {
//     UbattInt[0] += analogRead(U0);
//     UbattInt[1] += analogRead(U1);
//     UbattInt[2] += analogRead(U2);
//   }
//   // вывод
//   for_all_batteries {
//     Ubatt[BattNum] = (UbattInt[BattNum] >> 3);
//     UbattFloat[BattNum] = AdcToVoltage(Ubatt[BattNum]);
//   }
// }

// ПОДСТРОЙКА ТОКОВ
void CalcCurrents() {
  // аккумулятор 0
  if (SwitchCounter[0] > 0)
  {
    // Выдержка времени на переключение реле по 50 мс
    if (SwitchCounter[0] == 300)
      digitalWrite(on0, LOW);
    if (SwitchCounter[0] == 30)
    {
      digitalWrite(dis0, discharge[0]);
      current[0] = 0;
    }
    if (SwitchCounter[0] == 1)
      digitalWrite(on0, HIGH);

    analogWrite(pwm0, 0);
    SwitchCounter[0]--;
  }
  else
  {
    if (current[0] < desiredCurrent[0])
      current[0]++;
    if (current[0] > desiredCurrent[0])
      current[0]--;
    analogWrite(pwm0, current[0]);
  }

  // аккумулятор 1
  if (SwitchCounter[1] > 0) {
    // Выдержка времени на переключение реле по 50 мс
    if (SwitchCounter[1] == 300) digitalWrite(on1, LOW);
    if (SwitchCounter[1] == 30) {
      digitalWrite(dis1, discharge[1]);
      current[1] = 0;
    }
    if (SwitchCounter[1] == 1) digitalWrite(on1, HIGH);
    analogWrite(pwm1, 0);
    SwitchCounter[1]--;
  } else {
    if (current[1] < desiredCurrent[1]) current[1]++;
    if (current[1] > desiredCurrent[1]) current[1]--;
    analogWrite(pwm1, current[1]);
  }

  // аккумулятор 2
  if (SwitchCounter[2] > 0) {
    // Выдержка времени на переключение реле по 50 мс
    if (SwitchCounter[2] == 300) digitalWrite(on2, LOW);
    if (SwitchCounter[2] == 30) {
      digitalWrite(dis2, discharge[2]);
      current[2] = 0;
    }
    if (SwitchCounter[2] == 1) digitalWrite(on2, HIGH);
    analogWrite(pwm2, 0);
    SwitchCounter[2]--;
  } else {
    if (current[2] < desiredCurrent[2]) current[2]++;
    if (current[2] > desiredCurrent[2]) current[2]--;
    analogWrite(pwm2, current[2]);
  }
}

// ВЫВОД СОСТОЯНИЙ
void SetOutputs() {
  // разрешение
  if (SwitchCounter[0] == 0) digitalWrite(on0, on[0]);
  if (SwitchCounter[1] == 0) digitalWrite(on1, on[1]);
  if (SwitchCounter[2] == 0) digitalWrite(on2, on[2]);
  // направление
  digitalWrite(dis0, discharge[0]);
  digitalWrite(dis1, discharge[1]);
  digitalWrite(dis2, discharge[2]);
  // ШИМ
  analogWrite(pwm0, current[0]);
  analogWrite(pwm1, current[1]);
  analogWrite(pwm2, current[2]);
}

// ОБРАТНАЯ СВЯЗЬ
/*void FeedbackTest() {
  Serial.println();
  Serial.print("Cycle ");
  Serial.println(ChargeCycles[0]);
  // Состояние
  switch (BattState[0]) {
    case 0: {
      Serial.print("0 pause ");
      break;
    }
    case 1: {
      Serial.print("1 charge ");
      break;
    }
    case 2: {
      Serial.print("2 discharge ");
      break;
    }
    case 3: {
      Serial.print("3 measure dis ");
      break;
    }
    case 4: {
      Serial.print("4 finished ");
      break;
    }
    case 5: {
      Serial.print("5 measure ch ");
      break;
    }
  }
  Serial.println(dtCounter[0]);
  // Напряжение
  Serial.print("U0 ");
  Serial.print(Ubatt[0]);
  Serial.print(" ");
  Serial.println(Ubatt[0] * 0.004839); // k пересчета 4.95/1023 = 0.004839  
  // Ток
  Serial.print("I0 ");
  Serial.print(desiredCurrent[0]);
  Serial.print(" ");
  if (discharge[0]) Serial.print("d"); else Serial.print("c");
  Serial.println(desiredCurrent[0] * 0.03922); // k пересчета 10.0/255 = 0.03922
}*/

void StartFeedback() {  // 3 кб/мин, 150 Мб/месяц
  Serial.println("Cycles 0;State 0;U 0;I 0;Cycles 1;State 1;U 1;I 1;Cycles 2;State 2;U 2;I 2");
}

#define FEEDBACK_PERIOD    (millis_t)1000
void Feedback(battery_t *bat)
{
  static millis_t period = millis();

  if( (millis() - period) < FEEDBACK_PERIOD)
    return;
  period = millis();

  int current;
  static char voltage_str[5];

  current = (bat->batt_state == BATT_STATE_PRE_DISCHARGE)?(-bat->target_current):(bat->target_current);

  dtostrf(bat->voltage, 2, 3, voltage_str);
  printf("BattNum:%u;ChargeCycles:%u;Ubatt:%s;desiredCurrent:%d;BattState:%s\n",
          bat->bat_num, ChargeCycles[bat->bat_num], voltage_str, current, BATT_STATE_STR(bat->batt_state));


  Serial.println(I_Bat0.filtred);
  Serial.println(AdcToVoltage(I_Bat0.filtred));
  Serial.println(bat->current);

}

// === ОСНОВНОЙ РАБОЧИЙ ЦИКЛ ===
// НАЧАЛЬНАЯ НАСТРОЙКА
void setup()
{
  Serial.begin(115200);  // ОТКЛЮЧИТЬ ЕСЛИ НЕ ИСПОЛЬЗУЕТСЯ
  // Настраиваем поток вывода и назначаем его стандартным stdout
  fdev_setup_stream(&serial_stdout, serial_putchar, NULL, _FDEV_SETUP_WRITE);
  stdout = &serial_stdout;

  delay(1000);
  InitVars();
  InitPorts();
  StartFeedback();

  for(int i = 0; i < AdcChannelsSize; ++i)
  {
    AdcChannels[i]->div     = 4;
    AdcChannels[i]->accum   = 0;
    AdcChannels[i]->filtred = 0;
    AdcChannels[i]->raw     = 0;
  }

  for(int i = 0; i < AdcChannelsSize; ++i)
  {
    AdcFilter(AdcChannels[i], AdcChannels[i]->raw);
  }

  ACS712_Init(&current_sensor_0, 5.0f, 1.0f, 0.04f);
  ACS712_Init(&current_sensor_1, 5.0f, 1.0f, 0.04f);
  ACS712_Init(&current_sensor_2, 5.0f, 1.0f, 0.04f);

  for(int i = 0; i < 100; ++i)
  {
    AdcFilter(&I_Bat0, analogRead(I0));
    AdcFilter(&I_Bat1, analogRead(I1));
    AdcFilter(&I_Bat2, analogRead(I2));
    delay(10);
  }

  ACS712_CalibrateZero(&current_sensor_0, AdcToVoltage(I_Bat0.filtred));
  ACS712_CalibrateZero(&current_sensor_1, AdcToVoltage(I_Bat1.filtred));
  ACS712_CalibrateZero(&current_sensor_2, AdcToVoltage(I_Bat2.filtred));

  BatteryInit(&Battery);
}

// БЕСКОНЕЧНЫЙ ЦИКЛ
void loop()
{
  BatteryRoutine(&Battery);
  MeasureVoltage();
  Feedback(&Battery);
  // if (millis() > oldMillis) {
  //   oldMillis = oldMillis + 1000;
  //   MeasureVoltage();
  //   RealizeStates();
  //   SetOutputs();
  //   Feedback();  // ОТКЛЮЧИТЬ ЕСЛИ НЕ ИСПОЛЬЗУЕТСЯ
  // } else {
  //   if (oldMillis > 4294000000) {     // близки к переполнению
  //     if (millis() < 100000) {        // произошло переполнение
  //       oldMillis = millis() + 1000;  // переходим на новый цикл
  //     }
  //   }
  // }
  // delay(1);
  // CalcCurrents();
}
// ----------------------------------------------------------------------------
void BatteryInit(battery_t *bat)
{
  bat->batt_state = BATT_STATE_INIT; // режим работы батареи
  bat->bat_type   = BAT_LION;
  bat->bat_num    = 0;

  bat->voltage = 0;
  bat->current = 0;
  bat->target_current = 0;

  bat->routine_millis = millis();
  bat->relax_mesure; // ChargeMeasureLength // Длительность выдержки перед измерением напряжения, с

  bat->max_lim_voltage = 4.3f;
  bat->min_lim_voltage = 3.0f;

// параметры циклирования батареи
  bat->cycle_charge_current     = 500;
  bat->cycle_discharge_current  = 500;
  bat->cycle_max_voltage        = 4.2f;
  bat->cycle_min_voltage        = 3.2f;
  bat->cycles_before_mesure     = 10; // MeasureCapacityCycles

  // bat->PID_Controller = nullptr;

  bat->batt_connect    = Batt0Connect;
  bat->batt_chrg_disch = Batt0ChrgDisch;
  bat->set_pwm         = Batt0SetPwm;
}
// ----------------------------------------------------------------------------
void ChargeRegulator(battery_t *bat)
{
// текущие параметры
  float voltage = bat->voltage;
  float current = bat->current;

  float max_lim_voltage = bat->max_lim_voltage; // 4.3f
  float min_lim_voltage = bat->min_lim_voltage; // 3.0f

// параметры циклирования батареи
  float cycle_charge_current = bat->cycle_charge_current;
  float cycle_max_voltage = bat->cycle_max_voltage;

// вычисление между текущим и целевым напряжением
  float delta_oe = 1;
// пересчёт в зарядный ток
  if(voltage < 4.1)
    delta_oe = 1;
  else // снижение тока в конце заряда
  {
    // delta_oe = (cycle_max_voltage - voltage)/(cycle_max_voltage - 4.1);
    // if (delta_oe < 0.0f) delta_oe = 0.0f;
    // if (delta_oe > 1.0f) delta_oe = 1.0f;
  }

  current = delta_oe * cycle_charge_current;

  if(bat->target_current < current)
    bat->target_current++;
  else
    bat->target_current = (current<10)?(10):(current);

  // bat->current = ACS712_GetCurrent(&current_sensor_0, AdcToVoltage(I_Bat0.filtred)); // bat->target_current;
  // bat->current = I_Bat0.filtred; // bat->target_current;

  bat->set_pwm(bat->target_current);
}
// ----------------------------------------------------------------------------
void DischargeRegulator(battery_t *bat)
{
// текущие параметры
  float voltage = bat->voltage;
  float current = bat->current;

  float max_lim_voltage = bat->max_lim_voltage; // 4.3f
  float min_lim_voltage = bat->min_lim_voltage; // 3.0f

// параметры циклирования батареи
  float cycle_discharge_current = bat->cycle_discharge_current;
  float cycle_min_voltage = bat->cycle_min_voltage;

// вычисление между текущим и целевым напряжением
  float delta_oe = 1;
// пересчёт в зарядный ток
  if(voltage > 3.25)
    delta_oe = 1;
  else // снижение тока в конце заряда
  {
    delta_oe = (voltage - cycle_min_voltage)/(3.25 - cycle_min_voltage);
    if (delta_oe < 0.0f) delta_oe = 0.0f;
    if (delta_oe > 1.0f) delta_oe = 1.0f;
  }

  current = delta_oe * cycle_discharge_current;

  if(bat->target_current < current)
    bat->target_current++;
  else
    bat->target_current = (current < 10)?(10):(current);

  // bat->current = ACS712_GetCurrent(&current_sensor_0, AdcToVoltage(I_Bat0.filtred)); // bat->target_current;

  bat->set_pwm(bat->target_current);
}
// ----------------------------------------------------------------------------
void BatteryRoutine(battery_t *bat)
{
  static int cycles = 100;
  if(bat == nullptr)
    return;

  if( (millis() - bat->routine_millis) < ROUTINE_MILLIS)
    return;
  bat->routine_millis = millis();

  bat->voltage = UbattFloat[0];
  bat->current = ACS712_GetCurrent(&current_sensor_0, AdcToVoltage(I_Bat0.filtred));



  switch(bat->batt_state)
  {
    case BATT_STATE_INIT:
      bat->batt_connect(false);
      bat->batt_chrg_disch(false);
      bat->current = 0;
      if(--cycles == 0)
      bat->batt_state = BATT_STATE_CHARGE;
      break;
    case BATT_STATE_PRE_DISCHARGE:
      bat->batt_connect(true);
      bat->batt_chrg_disch(false);
      // bat->target_current = bat->cycle_discharge_current;
      // bat->current = bat->cycle_discharge_current;
      // bat->set_pwm(bat->target_current);
      DischargeRegulator(bat);
      if(bat->voltage < bat->cycle_min_voltage)
      {
        bat->batt_state = BATT_STATE_CHARGE;
      }
      break;
    case BATT_STATE_CHARGE:
      bat->batt_connect(true);
      bat->batt_chrg_disch(true);

      ChargeRegulator(bat);
      // TODO условием окончания заряда должно быть падения тока до минимального
      // или критическое максимальное напряжение
      if(bat->voltage > bat->cycle_max_voltage)
      {
        bat->batt_state = BATT_STATE_CHARGE_RELAX;
      }
      break;
    case BATT_STATE_CHARGE_RELAX:
      delay(1000);
      bat->batt_state = BATT_STATE_PRE_DISCHARGE;

      break;
    default:
      break;
  }

}
// ----------------------------------------------------------------------------
// Функция-обертка для отправки одного символа в Serial
int serial_putchar(char c, FILE* f) {
  if (c == '\n') {
    Serial.write('\r');  // Добавляем возврат каретки для корректного переноса строк
  }
  Serial.write(c);
  return 0;
}
// ----------------------------------------------------------------------------
void Batt0Connect(bool conn_disc) // подключение/отключение батареи к схеме
{
  if(conn_disc)
    digitalWrite(on0, HIGH);
  else
    digitalWrite(on0, LOW);
}
// ----------------------------------------------------------------------------
void Batt0ChrgDisch(bool chrg_disch) // включение заряда/разряда
{
  if(chrg_disch)
    digitalWrite(dis0, LOW);
  else
    digitalWrite(dis0, HIGH);
}
// ----------------------------------------------------------------------------
void Batt0SetPwm(uint16_t pwm) // включение заряда/разряда
{
  analogWrite(pwm0, pwm);
}
// ----------------------------------------------------------------------------
// === ПЕРЕХОДЫ МЕЖДУ СОСТОЯНИЯМИ ===

//  Переход в состояние 0 = разряд минимальным током
void startState0(int BattN)
{
  dtCounter[BattN] = 0;
  desiredCurrent[BattN] = 0;
  on[BattN] = false;
  if (discharge[BattN] == false) SwitchCounter[BattN] = 100;
  discharge[BattN] = true;
  BattState[BattN] = 0;
}

//  Переход в состояние 1 = зарядка
void startState1(int BattN)
{
  // Отметки выходов на батарею
  dtCounter[BattN] = 0;
  desiredCurrent[BattN] = ChargeCurrent;
  on[BattN] = true;
  if (discharge[BattN]) SwitchCounter[BattN] = 100;
  discharge[BattN] = false;
  // Установка состояния
  BattState[BattN] = 1;
}

//  Переход в состояние 2 = движение в цикле
void startState2(int BattN)
{
  // Отметки выходов на батарею
  dtCounter[BattN] = 0;
  desiredCurrent[BattN] = 0;
  on[BattN] = true;
  if (discharge[BattN] == false) SwitchCounter[BattN] = 100;
  discharge[BattN] = true;
  // Установка состояния
  BattState[BattN] = 2;
}

//  Переход в состояние 3 = ожидание измерения напряжения (разряд)
void startState3(int BattN)
{
  // Отметки выходов на батарею
  dtCounter[BattN] = 0;
  desiredCurrent[BattN] = 0;
  on[BattN] = true;
  if (discharge[BattN] == false) SwitchCounter[BattN] = 100;
  discharge[BattN] = true;
  // Установка состояния
  BattState[BattN] = 3;
}

//  Переход в состояние 4 = останов работы
void startState4(int BattN)
{
  // Отметки выходов на батарею
  dtCounter[BattN] = 0;
  desiredCurrent[BattN] = 0;
  on[BattN] = false;
  discharge[BattN] = false;
  // Световая индикация (?)
  // Установка состояния
  BattState[BattN] = 4;
}

//  Переход в состояние 5 = ожидание измерения напряжения (заряд)
void startState5(int BattN)
{
  // Отметки выходов на батарею
  dtCounter[BattN] = 0;
  desiredCurrent[BattN] = 0;
  on[BattN] = true;
  if (discharge[BattN]) SwitchCounter[BattN] = 100;
  discharge[BattN] = false;
  // Установка состояния
  BattState[BattN] = 5;
}

//  Переход в состояние 6 = поверочный разряд
void startState6(int BattN)
{
  // Отметки выходов на батарею
  dtCounter[BattN] = 0;
  desiredCurrent[BattN] = CalibrDishargeCurrent;
  on[BattN] = true;
  if (discharge[BattN] == false) SwitchCounter[BattN] = 100;
  discharge[BattN] = true;
  // Установка состояния
  BattState[BattN] = 6;
}


// СОСТОЯНИЯ КАЛИБРОВКИ АККУМУЛЯТОРОВ

//  Переход в состояние 11 = первичный разряд
void startState11(int BattN)
{
  // Отметки выходов на батарею
  dtCounter[BattN] = 0;
  desiredCurrent[BattN] = CalibrDishargeCurrent;
  on[BattN] = true;
  if (discharge[BattN] == false)
    SwitchCounter[BattN] = 100;
  discharge[BattN] = true;
  // Установка состояния
  BattState[BattN] = 11;
}

//  Переход в состояние 12 = калибровочный заряд
void startState12(int BattN)
{
  // Отметки выходов на батарею
  dtCounter[BattN] = 0;
  desiredCurrent[BattN] = CalibrChargeCurrent;
  on[BattN] = true;
  if (discharge[BattN]) SwitchCounter[BattN] = 100;
  discharge[BattN] = false;
  // Установка состояния
  BattState[BattN] = 12;
}

//  Переход в состояние 13 = повторный разряд
void startState13(int BattN)
{
  // Отметки выходов на батарею
  dtCounter[BattN] = 0;
  desiredCurrent[BattN] = CalibrDishargeCurrent;
  on[BattN] = true;
  if (discharge[BattN] == false) SwitchCounter[BattN] = 100;
  discharge[BattN] = true;
  // Установка состояния
  BattState[BattN] = 13;
}

// Переход на финиш или в разряд - проверка условия
void DischargeOrFinish(int BattN) {
  if (ChargeCycles[BattN] >= MaxChargeCycles) {  // ((dtCounter[BattN] < MinChargeLength) ||  ??? как это реализовать и надо ли реализовывать
                                                 // это ограничение по слишком короткой длительности процесса разряда (по потере емкости)
    startState4(BattN);                          // выполнены условия окончания эксперимента
  } else {
    ChargeCycles[BattN]++;  // Отмечаем прохождение цикла зарядки
    if ((ChargeCycles[BattN] % MeasureCapacityCycles == 0) || (ChargeCycles[BattN] < StartTestCycles)) {
      startState6(BattN);  // запуск разряда батареи
    } else {
      startState2(BattN);  // запуск разряда батареи
    }
  }
}

// === РЕАЛИЗАЦИЯ СОСТОЯНИЙ ===
void RealizeStates(void)
{
  for_all_batteries {
    switch (BattState[BattNum]) {
      // Состояние 0 = инициализация системы
      case BATT_STATE_INIT:
        {
          // переход в состояние 6 или 11 в зависимости от управляющего входа D1 (pin 3)
          if (dtCounter[BattNum] >= StartPause) {
            // Выбор начального состояния
            if (digitalRead(ModePin) == HIGH) {
              // Есть напряжение на пине 3
              startState11(BattNum);  // Начинаем цикл калибровки аккумулятора (состояния 11-13, 4)
            } else {
              startState5(BattNum);  // Начинаем цикл испытания аккумулятора (состояния 1-4)
            }
            break;
          }
          // Итерация
          dtCounter[BattNum]++;
          break;
        }

      // Состояние 1 = заряд батареи
      case BATT_STATE_CHARGE:
        {
          // Изменение режима - не производится
          // Условия перехода в другие состояния

          if (ChargeConstCurrent) {                    // заряд постоянным током
            if (dtCounter[BattNum] >= ChargeLength) {  // Если батарея позаряжалась достаточно долго
              startState5(BattNum);                    // запуск проверки уровня напряжения
            }
            if (Ubatt[BattNum] > DynamicChargedVoltage) {  // Защита по превышению напряжения
              DischargeOrFinish(BattNum);
            }
            // Итерация
            dtCounter[BattNum]++;
          } else  // заряд уменьшающимся током до заданного динамического напряжения
          {
            if (Ubatt[BattNum] > DynamicChargedVoltage) {
              desiredCurrent[BattNum]--;
              if (desiredCurrent[BattNum] < 2) {
                DischargeOrFinish(BattNum);
              }
            }
          }

          break;
        }

      // Состояние 2 = разряд батареи в цикле
      case BATT_STATE_CHARGE_IN_CYCLE:
        {
          // Изменение режима батареи
          // Чтение уровня из памяти
          desiredCurrent[BattNum] = pgm_read_word_near(DriveCycle + dtCounter[BattNum]);
          // Выбор режима
          if (desiredCurrent[BattNum] >= 10000) {
            if (discharge[BattNum]) {
              discharge[BattNum] = false;  // Заряд
              SwitchCounter[BattNum] = 100;
            }
            desiredCurrent[BattNum] = desiredCurrent[BattNum] - 10000;
          } else {
            if (discharge[BattNum] == false) {
              discharge[BattNum] = true;  // Разряд
              SwitchCounter[BattNum] = 100;
            }
          }
          // Условия перехода в другие состояния
          if (dtCounter[BattNum] >= DriveCycleLength) {  // по длине цикла
            startState3(BattNum);
          }
          if (Ubatt[BattNum] < DynamicDischargedVoltage) {  // по предельному разряду
            //Serial.println("Low volt");
            startState1(BattNum);
          }
          // Итерация
          dtCounter[BattNum]++;
          break;
        }

      // Состояние 3 = выдержка перед измерением напряжения на батарее (разряд)
      case BATT_STATE_CHARGE_RELAX:
        {
          // Изменение режима - не производится
          // Условия перехода в другие состояния
          if (dtCounter[BattNum] >= ChargeMeasureLength) {
            if (UbattFloat[BattNum] < DischargedVoltage) {
              startState1(BattNum);  // запуск заряда батареи
            } else {
              startState2(BattNum);  // запуск цикла разряда батареи
            }
          }
          // Итерация
          dtCounter[BattNum]++;
          break;
        }

      // Состояние 5 = выдержка перед измерением напряжения на батарее (заряд)
      case BATT_STATE_DISCHARGE_RELAX:
        {
          // Изменение режима - не производится
          // Условия перехода в другие состояния
          if (dtCounter[BattNum] >= ChargeMeasureLength) {
            if (UbattFloat[BattNum] > ChargedVoltage) {
              DischargeOrFinish(BattNum);
            } else {
              startState1(BattNum);  // запуск заряда батареи
            }
          }
          // Итерация
          dtCounter[BattNum]++;
          break;
        }

      // Состояние 6 = разряд батареи постоянным током (измерительный)
      case BATT_STATE_DISCHARGE_MESUR:
        {
          // Изменение режима - не производится
          // Условия перехода в другие состояния
          if (UbattFloat[BattNum] < CalibrDischargedVoltage) {  // Если батарея разяжена
            startState5(BattNum);                          // запуск цикла заряда батареи
          }
          // Итерация - счетчик нигде не используется
          //dtCounter[BattNum]++;
          break;
        }


      // Калибровочные состояния

      // Состояние 11 = разряд батареи постоянным током (предварительный)
      case BATT_STATE_PRE_DISCHARGE:
        {
          // Изменение режима - не производится
          // Условия перехода в другие состояния
          if (UbattFloat[BattNum] < CalibrDischargedVoltage) {  // Если батарея заряжена
            startState12(BattNum);                         // запуск цикла разряда батареи без проверки по длительности заряда и числу циклов
          }
          // Итерация - счетчик нигде не используется
          //dtCounter[BattNum]++;
          break;
        }

      // Состояние 12 = заряд батареи
      case BATT_STATE_CHARGE_2:
        {
          if (ChargeConstCurrent) {                       // заряд постоянным током
            if (UbattFloat[BattNum] > CalibrChargedVoltage) {  // Защита по превышению напряжения
              startState13(BattNum);                      // запуск цикла разряда батареи без проверки по длительности заряда и числу циклов
            }
            // Итерация - счетчик нигде не используется
            //dtCounter[BattNum]++;
          } else  // заряд уменьшающимся током до заданного динамического напряжения
          {
            if (UbattFloat[BattNum] > CalibrChargedVoltage) {
              desiredCurrent[BattNum]--;
              if (desiredCurrent[BattNum] < 2) {
                startState13(BattNum);  // запуск цикла разряда батареи без проверки по длительности заряда и числу циклов
              }
            }
          }
          break;
        }

      // Состояние 13 = разряд батареи постоянным током (после полного заряда)
      case BATT_STATE_DISCHARGE_FULL:
        {
          // Изменение режима - не производится
          // Условия перехода в другие состояния
          if (UbattFloat[BattNum] < CalibrDischargedVoltage) {  // Если батарея заряжена
            startState4(BattNum);                          // остановка циклирования //TODO а 4-го режима то и нету!!!
          }
          // Итерация - счетчик нигде не используется
          //dtCounter[BattNum]++;
          break;
        }
      case BATT_STATE_CALIB:
        
        on[0] = false;
        on[1] = false;
        on[2] = false;

        break;
    }
  }
}

// === ПРОЦЕДУРЫ ВВОДА-ВЫВОДА ===
// ИНИЦИАЛИЗАЦИЯ ПЕРЕМЕННЫХ
void InitVars()
{
  for_all_batteries
  {
    // set variables
    BattState[BattNum] = BATT_STATE_INIT; // BATT_STATE_CALIB;
    on[BattNum] = 0;
    discharge[BattNum] = 1;
    current[BattNum] = 0;
    desiredCurrent[BattNum] = 0;
    Ubatt[BattNum] = 0;
    UbattFloat[BattNum] = 0; AdcToVoltage(Ubatt[BattNum]);

    // set state
    startState0[BattNum];
  }
}
