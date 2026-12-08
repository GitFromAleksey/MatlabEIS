// Управление системой тестирования аккумуляторов

// библиотека для хранения констант в программной памяти
#include <avr/pgmspace.h>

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
  BATT_STATE_DISCHARGE_FULL   = 13  // Состояние 13 = разряд батареи постоянным током (после полного заряда)
} batt_state_t;

// === КОНСТАНТЫ ===
// Количество батареек
#define Nbatt 3
#define for_all_batteries for(int BattNum=0; BattNum<Nbatt; BattNum++)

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
#define ChargedVoltage 666 // 3,2 В = 655, 3,25 В = 666
#define DynamicChargedVoltage 736 // 3,4 В = 700; 3,45 В = 706 // надо добавить Ir = 1,5 A * 0,10..0,20 Ом = 0,15 .. 0,30 В

// Напряжение, до которого ведется разряд, в у.е.
#define DischargedVoltage 512 // 2,9 В = 594;  2,5 В = 512
#define DynamicDischargedVoltage 307 // 1,5 В = 450; 2,0 В = 409 // надо вычесть Ir = 5,0 A * 0,10..0,20 Ом = 0,5..1,0 В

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
#define CalibrChargedVoltage 860 //666
// Ток заряда
#define CalibrChargeCurrent 500 // 0,5 C = 0,8 A
// Напряжение разряда
#define CalibrDischargedVoltage 580 // 512
// Ток разряда
#define CalibrDishargeCurrent 500 // 1 C = 1,6 A TODO почему в 11-м режиме заряда применяется тот ток?

//904=443
//578-300=1,9266666666666666666666666666667
//712-343=2,0758017492711370262390670553936
//770-360=2,1388888888888888888888888888889
//785-372=2,1102150537634408602150537634409
//790-374=2,1122994652406417112299465240642
//800-383=2,0887728459530026109660574412533
//825-400=2,0625
//840-410=2,048780487804878048780487804878
//859-420=2,0452380952380952380952380952381

// НОЖКИ МК
// разрешение
#define on0 2 // D1
#define on1 4 // D1
#define on2 7 // D1
// направление
#define dis0 8 // D2
#define dis1 9 // D2
#define dis2 10 // D2
// величина ШИМ
#define pwm0 6 // Iin
#define pwm1 5 // Iin
#define pwm2 3 // Iin
// измеренное U
#define U0 A3 // U
#define U1 A4 // U
#define U2 A5 // U
// свободные ноги 11, 12
#define ModePin 12 // TODO разобраться что за пин


// === ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ ===

// ОПИСАНИЕ АККУМУЛЯТОРОВ
batt_state_t BattState[Nbatt] = {0}; // статус батарейки
int   dtCounter[Nbatt]; // Счетчик секунд начиная с 0 в каждом из режимов TODO добавить тип typedef second
int   SwitchCounter[Nbatt]; // Счетчиик выдержки времении при переключении
unsigned int ChargeCycles[Nbatt]; // Счетчик циклов полного заряда батареи

bool  on[Nbatt];        // Разрешение на работу батарейки
bool  discharge[Nbatt]; // Режим разряда, 0 - заряда
int   Ubatt[Nbatt];     // уровни напряжения на батарейках
int   current[Nbatt];   // мгновенное значение тока (ШИМ 0-255)
uint16_t desiredCurrent[Nbatt]; // желаемое значение тока

// СЛУЖЕБНЫЕ ПЕРЕМЕННЫЕ
unsigned long oldMillis = millis() + 1000; // время TODO перенести инициализацию в setup() TODO добавить typedef millisecond

//const char * BATT_STATE_STR[] = 
//{
//  "INIT\0",
//  "CHARGE\0",
//  "CHARGE_IN_CYCLE\0",
//  "CHARGE_RELAX\0",
//  "DISCHARGE_RELAX\0",
//  "DISCHARGE_MESUR\0",
//  "PRE_DISCHARGE\0",
//  "CHARGE_2\0",
//  "DISCHARGE_FULL\0"
//};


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
  if (ChargeCycles[BattN] >= MaxChargeCycles) { // ((dtCounter[BattN] < MinChargeLength) ||  ??? как это реализовать и надо ли реализовывать
                                                // это ограничение по слишком короткой длительности процесса разряда (по потере емкости)
    startState4(BattN); // выполнены условия окончания эксперимента
  } else {
    ChargeCycles[BattN]++; // Отмечаем прохождение цикла зарядки
    if ((ChargeCycles[BattN] % MeasureCapacityCycles == 0) || (ChargeCycles[BattN] < StartTestCycles)) {
      startState6(BattN); // запуск разряда батареи
    } else {
      startState2(BattN); // запуск разряда батареи
    }
  }
}



// === РЕАЛИЗАЦИЯ СОСТОЯНИЙ ===
void RealizeStates(void)
{
  for_all_batteries {
    switch (BattState[BattNum]) 
    {
      // Состояние 0 = инициализация системы
      case BATT_STATE_INIT: {
        // переход в состояние 6 или 11 в зависимости от управляющего входа D1 (pin 3)
        if (dtCounter[BattNum] >= StartPause) {
          // Выбор начального состояния
          if (digitalRead(ModePin) == HIGH) { 
            // Есть напряжение на пине 3
            startState11(BattNum); // Начинаем цикл калибровки аккумулятора (состояния 11-13, 4)
          } else {
            startState5(BattNum); // Начинаем цикл испытания аккумулятора (состояния 1-4)
          }
          break;
        }
        // Итерация
        dtCounter[BattNum]++;
        break;
      }
      
      // Состояние 1 = заряд батареи
      case BATT_STATE_CHARGE: {
        // Изменение режима - не производится
        // Условия перехода в другие состояния
        
        if (ChargeConstCurrent) { // заряд постоянным током
          if (dtCounter[BattNum] >= ChargeLength) { // Если батарея позаряжалась достаточно долго
            startState5(BattNum); // запуск проверки уровня напряжения
          }
          if (Ubatt[BattNum] > DynamicChargedVoltage) { // Защита по превышению напряжения
            DischargeOrFinish(BattNum);          
          }
          // Итерация
          dtCounter[BattNum]++;
        } 
        else // заряд уменьшающимся током до заданного динамического напряжения
        {
          if (Ubatt[BattNum] > DynamicChargedVoltage)
          {
            desiredCurrent[BattNum]--;
            if (desiredCurrent[BattNum] < 2) {
              DischargeOrFinish(BattNum);
            }
          }
        }
        
        break;      
      }
      
      // Состояние 2 = разряд батареи в цикле
      case BATT_STATE_CHARGE_IN_CYCLE: {
        // Изменение режима батареи
        // Чтение уровня из памяти
        desiredCurrent[BattNum] = pgm_read_word_near(DriveCycle + dtCounter[BattNum]);
        // Выбор режима
        if (desiredCurrent[BattNum] >= 10000) { 
          if (discharge[BattNum]) {
            discharge[BattNum] = false; // Заряд
            SwitchCounter[BattNum] = 100;
          }
          desiredCurrent[BattNum] = desiredCurrent[BattNum] - 10000;
        } else {
          if (discharge[BattNum] == false) {
            discharge[BattNum] = true; // Разряд
            SwitchCounter[BattNum] = 100;
          }
        }
        // Условия перехода в другие состояния
        if (dtCounter[BattNum] >= DriveCycleLength) { // по длине цикла
          startState3(BattNum);
        }
        if (Ubatt[BattNum] < DynamicDischargedVoltage) { // по предельному разряду
          //Serial.println("Low volt");          
          startState1(BattNum); 
        }
        // Итерация
        dtCounter[BattNum]++;
        break;            
      }
      
      // Состояние 3 = выдержка перед измерением напряжения на батарее (разряд)
      case BATT_STATE_CHARGE_RELAX: {
        // Изменение режима - не производится
        // Условия перехода в другие состояния
        if (dtCounter[BattNum] >= ChargeMeasureLength) {
          if (Ubatt[BattNum] < DischargedVoltage) {
            startState1(BattNum); // запуск заряда батареи
          } else {
            startState2(BattNum); // запуск цикла разряда батареи
          }
        }
        // Итерация
        dtCounter[BattNum]++;
        break;                  
      }
      
      // Состояние 5 = выдержка перед измерением напряжения на батарее (заряд)
      case BATT_STATE_DISCHARGE_RELAX: {
        // Изменение режима - не производится
        // Условия перехода в другие состояния
        if (dtCounter[BattNum] >= ChargeMeasureLength) {
          if (Ubatt[BattNum] > ChargedVoltage) { 
            DischargeOrFinish(BattNum);
          } else {
            startState1(BattNum); // запуск заряда батареи
          }
        }
        // Итерация
        dtCounter[BattNum]++;
        break;
      }

      // Состояние 6 = разряд батареи постоянным током (измерительный)
      case BATT_STATE_DISCHARGE_MESUR: {
        // Изменение режима - не производится
        // Условия перехода в другие состояния
        if (Ubatt[BattNum] < CalibrDischargedVoltage) { // Если батарея разяжена
          startState5(BattNum); // запуск цикла заряда батареи 
        }
        // Итерация - счетчик нигде не используется
        //dtCounter[BattNum]++;
        break;      
      }

      
      // Калибровочные состояния
      
      // Состояние 11 = разряд батареи постоянным током (предварительный)
      case BATT_STATE_PRE_DISCHARGE: {
        // Изменение режима - не производится
        // Условия перехода в другие состояния
        if (Ubatt[BattNum] < CalibrDischargedVoltage) { // Если батарея заряжена
          startState12(BattNum); // запуск цикла разряда батареи без проверки по длительности заряда и числу циклов
        }
        // Итерация - счетчик нигде не используется
        //dtCounter[BattNum]++;
        break;      
      }
      
      // Состояние 12 = заряд батареи
      case BATT_STATE_CHARGE_2: {
        if (ChargeConstCurrent) { // заряд постоянным током
          if (Ubatt[BattNum] > CalibrChargedVoltage) { // Защита по превышению напряжения
            startState13(BattNum); // запуск цикла разряда батареи без проверки по длительности заряда и числу циклов         
          }
          // Итерация - счетчик нигде не используется
          //dtCounter[BattNum]++;
        } 
        else // заряд уменьшающимся током до заданного динамического напряжения
        {
          if (Ubatt[BattNum] > CalibrChargedVoltage)
          {
            desiredCurrent[BattNum]--;
            if (desiredCurrent[BattNum] < 2) {
              startState13(BattNum); // запуск цикла разряда батареи без проверки по длительности заряда и числу циклов
            }
          }
        }
        break;      
      }
      
      // Состояние 13 = разряд батареи постоянным током (после полного заряда)
      case BATT_STATE_DISCHARGE_FULL: {
        // Изменение режима - не производится
        // Условия перехода в другие состояния
        if (Ubatt[BattNum] < CalibrDischargedVoltage) { // Если батарея заряжена
          startState4(BattNum); // остановка циклирования //TODO а 4-го режима то и нету!!!
        }
        // Итерация - счетчик нигде не используется
        //dtCounter[BattNum]++;
        break;      
      }
    }
  }
}



// === ПРОЦЕДУРЫ ВВОДА-ВЫВОДА ===
// ИНИЦИАЛИЗАЦИЯ ПЕРЕМЕННЫХ
void InitVars() {
  for_all_batteries {
    // set variables 
    BattState[BattNum] = 0;
    on[BattNum] = 0;
    discharge[BattNum] = 1;
    current[BattNum] = 0;
    desiredCurrent[BattNum] = 0;
    Ubatt[BattNum] = 0; 
    
    // set state
    startState0[BattNum];
  }
}

// ИНИЦИАЛИЗАЦИЯ ПОРТОВ
void InitPorts() {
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
  pinMode(ModePin, INPUT);
  // Внешний источник опорного напряжения
  analogReference(EXTERNAL); // обязательно подать 5В на ARef и на Vin !!!!!!!
}

// ИЗМЕРЕНИЕ НАПРЯЖЕНИЙ
void MeasureVoltage() {
  // инициализация промежуточной переменной
  int UbattInt[Nbatt];
  for_all_batteries {
    UbattInt[BattNum] = 0;
  }
  // многократное измерение
  for (int i = 0; i < 8; i++) {
    UbattInt[0] += analogRead(U0);
    UbattInt[1] += analogRead(U1);
    UbattInt[2] += analogRead(U2);
  }
  // вывод
  for_all_batteries {
    Ubatt[BattNum] = (UbattInt[BattNum] >> 3);  
  }
}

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
    if (SwitchCounter[1] ==  1) digitalWrite(on1, HIGH);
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
    if (SwitchCounter[2] ==  1) digitalWrite(on2, HIGH);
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

void StartFeedback() { // 3 кб/мин, 150 Мб/месяц
    Serial.println("Cycles 0;State 0;U 0;I 0;Cycles 1;State 1;U 1;I 1;Cycles 2;State 2;U 2;I 2");
}

void Feedback() // 3 кб/мин, 150 Мб/месяц
{
  for_all_batteries
  {
    Serial.print("BattNum:"); Serial.print(BattNum); Serial.print(";");
    Serial.print("ChargeCycles:"); Serial.print(ChargeCycles[BattNum]); Serial.print(";");
    Serial.print("Ubatt:"); Serial.print(Ubatt[BattNum]); Serial.print(";");
    Serial.print("desiredCurrent:"); (discharge[BattNum])?(Serial.print("-")):(Serial.print("+")); Serial.print(desiredCurrent[BattNum]); Serial.print(";");
    Serial.print("BattState:"); Serial.print(BattState[BattNum]);
    Serial.println();
//    Serial.print(ChargeCycles[BattNum]);
//    Serial.print(";");
//    Serial.print(BattState[BattNum]);
//    Serial.print(";");
//    Serial.print(Ubatt[BattNum]);
//    Serial.print(";");
//    if (discharge[BattNum]) 
//      Serial.print("-");
//    Serial.print(desiredCurrent[BattNum]);
//    Serial.print(";");
//    Serial.println();
  }
//  Serial.println();
}


// === ОСНОВНОЙ РАБОЧИЙ ЦИКЛ ===
// НАЧАЛЬНАЯ НАСТРОЙКА
void setup() {
  delay(1000);
  InitVars();
  InitPorts();
  Serial.begin(9600); // ОТКЛЮЧИТЬ ЕСЛИ НЕ ИСПОЛЬЗУЕТСЯ
  StartFeedback();
}

// БЕСКОНЕЧНЫЙ ЦИКЛ
void loop()
{
  if (millis() > oldMillis) {
    oldMillis = oldMillis + 1000;
    MeasureVoltage();
    RealizeStates();
    SetOutputs();
    Feedback(); // ОТКЛЮЧИТЬ ЕСЛИ НЕ ИСПОЛЬЗУЕТСЯ
  } else {
    if (oldMillis > 4294000000) { // близки к переполнению
      if (millis() < 100000) { // произошло переполнение
        oldMillis = millis() + 1000; // переходим на новый цикл
      }
    }
  }
  delay(1);
  CalcCurrents();
}
