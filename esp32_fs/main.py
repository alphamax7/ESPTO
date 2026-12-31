# ESP32 Main Application
# Synced automatically with your ESP32
import time
from machine import Pin

led = Pin(2, Pin.OUT)

print("ESP32 is running main.py!")
for i in range(3):
    led.value(1)
    time.sleep(0.2)
    led.value(0)
    time.sleep(0.2)

print("Done blink test.")
