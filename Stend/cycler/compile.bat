"C:\Program Files\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe" compile --fqbn arduino:avr:nano --output-dir .\build .\cycler.ino
"C:\Program Files\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe" --log upload -p COM5 --fqbn arduino:avr:nano .\cycler.ino
pause