#
# Thermostat - This is the Python code used to demonstrate
# the functionality of the thermostat that we have prototyped throughout
# the course. 
#
# This code works with the test circuit that was built for module 7.
#
# Functionality:
#
# The thermostat has three states: off, heat, cool
#
# The lights will represent the state that the thermostat is in.
#
# If the thermostat is set to off, the lights will both be off.
#
# If the thermostat is set to heat, the Red LED will be fading in 
# and out if the current temperature is blow the set temperature;
# otherwise, the Red LED will be on solid.
#
# If the thermostat is set to cool, the Blue LED will be fading in 
# and out if the current temperature is above the set temperature;
# otherwise, the Blue LED will be on solid.
#
# One button will cycle through the three states of the thermostat.
#
# One button will raise the setpoint by a degree.
#
# One button will lower the setpoint by a degree.
#
# The LCD display will display the date and time on one line and
# alternate the second line between the current temperature and 
# the state of the thermostat along with its set temperature.
#
# The Thermostat will send a status update to the TemperatureServer
# over the serial port every 30 seconds in a comma delimited string
# including the state of the thermostat, the current temperature
# in degrees Fahrenheit, and the setpoint of the thermostat.
#
#------------------------------------------------------------------
# Ryan Schermerhorn
#------------------------------------------------------------------
# 1.5   |   Thermostat CS-350
#------------------------------------------------------------------
#    1          Initial Development
#------------------------------------------------------------------

##
## Import necessary to provide timing in the main loop
##
from time import monotonic, sleep
from datetime import datetime

##
## Imports required to allow us to build a fully functional state machine
##
from statemachine import StateMachine, State # type: ignore

##
## Imports necessary to provide connectivity to the 
## thermostat sensor and the I2C bus
##
import board # type: ignore
import adafruit_ahtx0 # type: ignore

##
## These are the packages that we need to pull in so that we can work
## with the GPIO interface on the Raspberry Pi board and work with
## the 16x2 LCD display
##
# import board - already imported for I2C connectivity
import digitalio # type: ignore
import adafruit_character_lcd.character_lcd as characterlcd # type: ignore

## This imports the Python serial package to handle communications over the
## Raspberry Pi's serial port. 
import serial # type: ignore

##
## Imports required to handle our Button, and our PWMLED devices
##
from gpiozero import Button, PWMLED # type: ignore

##
## This package is necessary so that we can delegate the blinking
## lights to their own thread so that more work can be done at the
## same time
##
from threading import Thread

##
## This is needed to get coherent matching of temperatures.
##
from math import floor

##
## Improving loop efficency 
import signal
from threading import Event

##
## DEBUG flag - boolean value to indicate whether or not to print 
## status messages on the console of the program
## 
DEBUG = True

##
## Create an I2C instance so that we can communicate with
## devices on the I2C bus.
##
i2c = board.I2C()

##
## Initialize our Temperature and Humidity sensor
##
thSensor = adafruit_ahtx0.AHTx0(i2c)

##
## Initialize our serial connection
##
## Because we imported the entire package instead of just importing Serial and
## some of the other flags from the serial package, we need to reference those
## objects with dot notation.
##
## e.g. ser = serial.Serial
##
ser = serial.Serial(
        port='/dev/ttyS0', # This would be /dev/ttyAM0 prior to Raspberry Pi 3
        baudrate = 115200, # This sets the speed of the serial interface in
                           # bits/second
        parity=serial.PARITY_NONE,      # Disable parity
        stopbits=serial.STOPBITS_ONE,   # Serial protocol will use one stop bit
        bytesize=serial.EIGHTBITS,      # We are using 8-bit bytes 
        timeout=1          # Configure a 1-second timeout
)

##
## Our two LEDs, utilizing GPIO 18, and GPIO 23
##
redLight = PWMLED(18)
blueLight = PWMLED(23)

# Managed display
class ManagedDisplay:
    def __init__(self):
        self.lcd_rs = digitalio.DigitalInOut(board.D17)
        self.lcd_en = digitalio.DigitalInOut(board.D27)
        self.lcd_d4 = digitalio.DigitalInOut(board.D5)
        self.lcd_d5 = digitalio.DigitalInOut(board.D6)
        self.lcd_d6 = digitalio.DigitalInOut(board.D13)
        self.lcd_d7 = digitalio.DigitalInOut(board.D26)
        self.lcd_columns = 16
        self.lcd_rows = 2
        self.lcd = characterlcd.Character_LCD_Mono(
            self.lcd_rs, self.lcd_en,
            self.lcd_d4, self.lcd_d5, self.lcd_d6, self.lcd_d7,
            self.lcd_columns, self.lcd_rows
        )
        self.lcd.clear()

    def cleanupDisplay(self):
        self.lcd.clear()
        self.lcd_rs.deinit()
        self.lcd_en.deinit()
        self.lcd_d4.deinit()
        self.lcd_d5.deinit()
        self.lcd_d6.deinit()
        self.lcd_d7.deinit()

    def clear(self):
        self.lcd.clear()

    def updateScreen(self, message):
        self.lcd.clear()
        self.lcd.message = message

screen = ManagedDisplay()

# Thermostat State Machine
class TemperatureMachine(StateMachine):
    "A state machine designed to manage our thermostat"

    off = State(initial=True)
    heat = State()
    cool = State()

    setPoint = 72
    endDisplay = False

    cycle = off.to(heat) | heat.to(cool) | cool.to(off)

    # --- State Handlers ---
    def on_enter_heat(self, event):
        self.updateLights() # refresh LEDs
        print("* Changing state to heat")

    def on_exit_heat(self, event):
        self.updateLights() # refresh LEDs

    def on_enter_cool(self, event):
        self.updateLights() # refresh LEDs
        print("* Changing state to cool")

    def on_exit_cool(self, event):
        self.updateLights() # refresh LEDs

    def on_enter_off(self, event):
        self.updateLights() # refresh LEDs
        print("* Changing state to off")


    # --- Button Handlers ---
    def processTempStateButton(self):
        if DEBUG:
            print("Cycling Temperature State")
        self.cycle()
        self.updateLights()  # refresh LEDs

    def processTempIncButton(self):
        if DEBUG:
            print("Increasing Set Point")
        self.setPoint += 1
        self.updateLights()  # refresh LEDs

    def processTempDecButton(self):
        if DEBUG:
            print("Decreasing Set Point")
        self.setPoint -= 1
        self.updateLights()  # refresh LEDs

    # --- LED Update ---
    def updateLights(self):
        temp = floor(self.getFahrenheit())

        if DEBUG:
            print(f"State: {self.current_state.id}")
            print(f"SetPoint: {self.setPoint}")
            print(f"Temp: {temp}")

        # Heat mode
        if self.current_state == self.heat:
            blueLight.off()  # ensure blue is off
            if temp < self.setPoint:
                redLight.pulse()
            else:
                redLight.on()

        # Cool mode
        elif self.current_state == self.cool:
            redLight.off()  # ensure red is off
            if temp > self.setPoint:
                blueLight.pulse()
            else:
                blueLight.on()

        # Off mode
        elif self.current_state == self.off:
            redLight.off()
            blueLight.off()

    # --- Display & Thread ---
    def run(self):
        Thread(target=self.manageMyDisplay, daemon=True).start()

    def getFahrenheit(self):
        return ((9 / 5) * thSensor.temperature) + 32

    def setupSerialOutput(self):
        temp_f = floor(self.getFahrenheit())
        return f"{self.current_state.id},{temp_f},{self.setPoint}"

    def manageMyDisplay(self):
        counter = 1
        altCounter = 1
        while not self.endDisplay:
            if DEBUG:
                print("Processing Display Info...")

            current_time = datetime.now()
            lcd_line_1 = current_time.strftime("%m/%d/%Y %H:%M") + "\n"

            if altCounter < 6:
                temp_f = floor(self.getFahrenheit())
                lcd_line_2 = f"Temp: {temp_f}F"
                altCounter += 1
            else:
                lcd_line_2 = f"{self.current_state.id.capitalize()} {self.setPoint}F"
                altCounter += 1
                if altCounter >= 11:
                    self.updateLights() # refresh LEDs
                    altCounter = 1

            screen.updateScreen(lcd_line_1 + lcd_line_2)

            if DEBUG:
                print(f"Counter: {counter}")
            if counter % 30 == 0:
                ser.write((self.setupSerialOutput() + "\n").encode())
                counter = 1
            else:
                counter += 1
            sleep(1)

        screen.cleanupDisplay()

# Instantiate thermostat
tsm = TemperatureMachine()
tsm.run()

# Buttons
greenButton = Button(24)
redButton = Button(12)
blueButton = Button(25)

greenButton.when_pressed = tsm.processTempStateButton
redButton.when_pressed = tsm.processTempIncButton
blueButton.when_pressed = tsm.processTempDecButton

# --- Improved Main Loop with Graceful Exit ---
shutdown_event = Event()

def handle_exit(signum, frame):
    print("Cleaning up. Exiting...")
    shutdown_event.set()
    tsm.endDisplay = True
    redLight.off()
    blueLight.off()
    screen.cleanupDisplay()

# Handle Ctrl+C
signal.signal(signal.SIGINT, handle_exit)

print("Thermostat running. Press Ctrl+C to exit.")
reset_activity_timer() # type: ignore

while not shutdown_event.is_set():
    shutdown_event.wait(timeout=1)  # wake up every second to check inactivity
    if monotonic() - last_activity_time > INACTIVITY_TIMEOUT: # type: ignore
        print("No activity detected for 10 minutes. Shutting down automatically.")
        handle_exit()