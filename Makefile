# Makefile for ESP32 WiFi Terminal

.PHONY: all build upload monitor clean help

all: build

build:
	pio run

upload:
	pio run --target upload

monitor:
	pio device monitor

upload-monitor:
	pio run --target upload && pio device monitor

clean:
	pio run --target clean

help:
	@echo "Available targets:"
	@echo "  make build          - Compile the firmware"
	@echo "  make upload         - Flash firmware to ESP32"
	@echo "  make monitor        - Open serial monitor"
	@echo "  make upload-monitor - Flash and immediately monitor"
	@echo "  make clean          - Remove build artifacts"
