#include "HardwareSerial.h"
#include "cli.h"
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <Arduino.h>

static char rx_buffer[CLI_MAX_LINE_LEN];
static uint8_t rx_index = 0;
static volatile bool cmd_ready = false;

// --- Прототипы обработчиков команд ---
static void cmd_help(int argc, char *argv[]);
static cli_command_t CliCmdHelp = {"help",   "Show available commands", cmd_help};
//// --- Таблица всех доступных команд ---
static const cli_command_t *CmdArray = NULL;
static uint16_t CmdArraySize = 0;

void CliInit(cli_command_t *cli_cmd_array, uint16_t array_size)
{
  rx_index     = 0;
  cmd_ready    = false;
  CmdArray     = cli_cmd_array;
  CmdArraySize = array_size;
  // printf("\r\nMCU CLI Ready. Type 'help' for commands.\r\n> ");
  Serial.println(F("\r\nMCU CLI Ready. Type 'help' for commands.> "));
}

// Эту функцию вызываем при получении каждого байта по UART
void cli_rx_char(char c) {
    if (cmd_ready) return; // Игнорируем ввод, пока предыдущая команда не обработана

    if (c == '\r' || c == '\n') {
        if (rx_index > 0) {
            rx_buffer[rx_index] = '\0';
            cmd_ready = true;
//            printf("\r\n");
        } else {
//            printf("\r\n> ");
        }
    } 
    else if (c == '\b' || c == 0x7F) { // Обработка Backspace
        if (rx_index > 0) {
            rx_index--;
            // printf("\b \b"); // Стираем символ в терминале
            Serial.println(F("\b \b")); // Стираем символ в терминале
        }
    } 
    else if (rx_index < (CLI_MAX_LINE_LEN - 1)) {
        // Принимаем только печатные ASCII символы
        if (c >= 32 && c <= 126) {
            rx_buffer[rx_index++] = c;
           char echo[2] = {c, '\0'};
//            printf(echo); // Эхо-ответ пользователю
            Serial.print(echo);
        }
    }
}

// Эту функцию крутим в main() -> while(1)
void cli_process(void)
{
  if (!cmd_ready)
    return;

  char *argv[CLI_MAX_ARGS];
  int argc = 0;

  // Разбиваем строку по пробелам на токены
  char *token = strtok(rx_buffer, " ");
  while (token != NULL && argc < CLI_MAX_ARGS) {
      argv[argc++] = token;
      token = strtok(NULL, " ");
  }

  // Ищем команду в таблице
  if( (argc > 0) && (CmdArray != NULL) )
  {
    bool found = false;
    for(size_t i = 0; i < CmdArraySize; i++)
    {
      if(strcmp(argv[0], CmdArray[i].name) == 0)
      {
        CmdArray[i].func(argc, argv);
        found = true;
        break;
      }
    }

    if(!found)
    {
      if(strcmp(argv[0], CliCmdHelp.name) == 0)
      {
        CliCmdHelp.func(argc, argv);
      }
      else
      {
        // printf("Unknown command. Type 'help'.\r\n");
        Serial.println(F("Unknown command. Type 'help'."));
      }
    }
  }

  // Сброс буфера и приглашение к следующему вводу
  rx_index = 0;
  cmd_ready = false;
  // printf("> ");
  Serial.println(F("> "));
}
// ================= РЕАЛИЗАЦИЯ КОМАНД =================
static void cmd_help(int argc, char *argv[])
{
  // printf("Available commands:\r\n");
  Serial.println();
  Serial.println(F("Available commands:"));

  if( (CmdArray == NULL) || (CmdArraySize == 0) )
  {
    // printf("cli commands array not init.\r\n");
    Serial.println(F("cli commands array not init.\r\n"));
    return;
  }

  for(size_t i = 0; i < CmdArraySize; i++)
  {
    // printf("  ");
    // printf(CmdArray[i].name);
    // printf("\t- ");
    // printf(CmdArray[i].help);
    // printf("\r\n");
    Serial.print(F("  "));
    Serial.print(CmdArray[i].name);
    Serial.print(F("\t- "));
    Serial.println(CmdArray[i].help);
  }
}

//static void cmd_led(int argc, char *argv[]) {
//    if (argc < 2) {
//        printf("Usage: led <on|off>\r\n");
//        return;
//    }
//    if (strcmp(argv[1], "on") == 0) {
//        // HAL_GPIO_WritePin(LED_GPIO_Port, LED_Pin, GPIO_PIN_SET);
//        printf("LED turned ON\r\n");
//    } else if (strcmp(argv[1], "off") == 0) {
//        // HAL_GPIO_WritePin(LED_GPIO_Port, LED_Pin, GPIO_PIN_RESET);
//        printf("LED turned OFF\r\n");
//    } else {
//        printf("Invalid argument. Use 'on' or 'off'\r\n");
//    }
//}

//static void cmd_status(int argc, char *argv[]) {
//    char msg[64];
//    // Пример форматированного вывода (можно подставить HAL_GetTick())
//    snprintf(msg, sizeof(msg), "System OK. Args count: %d\r\n", argc);
//    printf(msg);
//}

