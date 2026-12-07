import asyncio
import importlib
import logging
import tkinter as tk
from tkinter import ttk
from typing import Optional, Dict
import random
from time import sleep, time
import tkinter.font as tkfont
from bleak import BleakClient, BleakScanner
# no idea why I had to do this below
try:
    serial_asyncio = importlib.import_module("serial_asyncio")
except ImportError:
    serial_asyncio = None
# following enables the display on the Raspberry Pi when using Tkinter
import os
os.environ["DISPLAY"] = ":0"

# BTS7960 Motor Driver Setup (Hardware PWM via pigpio)
try:
    import pigpio
except ImportError:
    pigpio = None

# NUS (Nordic UART Service) UUIDs
NUS_SERVICE_UUID = "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"
NUS_RX_UUID = "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"  # Write to BLE device
NUS_TX_UUID = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"  # Read/Notify from BLE device

TARGET_DEVICE_NAME = "Squeezer"

SCALE_MAC="10:20:BA:2E:6D:A5"

# BTS7960 Motor Driver Pin Configuration (GPIO BCM numbering)
# Raspberry Pi 4 Hardware PWM: PWM0 on GPIO 12/18, PWM1 on GPIO 13/19
# Pin assignments for BTS7960 (adjust based on your wiring)
BTS7960_IN1 = 23  # GPIO 23 - Control direction (forward)
BTS7960_IN2 = 24  # GPIO 24 - Control direction (reverse)
BTS7960_EN = 18   # GPIO 18 - True Hardware PWM0 for speed control (alternative: GPIO 12)
BTS7960_PWM_FREQ = 20  # PWM frequency in Hz (true hardware PWM)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(message)s")
logging.getLogger("asyncio").setLevel(logging.INFO)

class AsyncScannerApp(tk.Tk):
    def __init__(self, serial_port: str):
        super().__init__()
        logging.info("\nInitializing AsyncScannerApp...")
        
        self.serial_port = serial_port
        self.attempt =0
        self.serial_sample_evt = asyncio.Event()  # set by read_serial_loop on each new SF sample
        self.auto_task: Optional[asyncio.Task] = None  # running AutoSendLoop, cancelled by STOP
        self.HFVal=0
        self.SFVal=0
        
        # Hardware communication objects
        self.ser_reader: Optional[asyncio.StreamReader] = None
        self.ser_writer: Optional[asyncio.StreamWriter] = None
        self.serial_read_task: Optional[asyncio.Task] = None
        self.ble_client: Optional[BleakClient] = None
        
        # BLE connection state management
        self.ble_connection_in_progress = False
        self.ble_last_connection_attempt = 0  # Timestamp of last attempt
        self.ble_connecting_to_mac = None  # Track which MAC we're connecting to
        self.ble_scanner: Optional[BleakScanner] = None  # Persistent scanner
        self.ble_consecutive_failures = 0  # Track consecutive connection failures
        self.ble_adapter_reset_attempted = False  # Track if we've tried adapter reset
        self.ble_reset_after_disconnect = False  # Flag to reset adapter after disconnect
        self.ble_connection_handshake_start = None  # Track when connect() was called for handshake logging suppression
        
        # BTS7960 Motor Driver initialization (pigpio hardware PWM)
        self.pi = None  # pigpio instance
        self.motor_enabled = False
        self.init_motor_driver()
                
        # mess with styles;
        self.style =ttk.Style(self)
        self.style.theme_use('clam')
        
        self.style.configure('TButton', background = 'ivory', width=0,foreground='indigo',padding=(0,5), borderwidth =3, font =('Helvetica',12,'bold'))
        self.style.configure('TLabel', background = 'light blue', foreground='magenta',font =('Helvetica',12,'bold'))
        self.style.configure('TLabelFrame', relief='raised', borderwidth =5)
        self.style.configure("TFrame", background ='light blue', bordercolor='yellow',borderwidth = 50, relief='groove')
        self.style.configure("WarningRD.TButton", foreground = 'red', background='light yellow', font=('Helvetica',16,'bold'))
        self.style.configure("WarningGN.TButton", foreground='green', background='light yellow', font=('Helvetica',16,'bold'))
        # Configure the 'Treeview.Heading' style globally
        self.style.configure("Treeview.Heading",background="light blue",foreground="green",font=("Helvetica", 11, "bold"))
        # Configure the frame container style
        self.style.configure("Custom.TLabelframe",
                             background="#f0f0f0",
                             bordercolor='red',
                             lightcolor='white',
                             darkcolor='darkred',
                             borderwidth=10,
                             relief="raised",)
        # Configure the title text inside the labelframe
        self.style.configure("Custom.TLabelframe.Label",background="#f0f0f0",foreground = 'magenta',font=("Helvetica", 16, "bold"),)
        # 
        # Runtime states
        self.is_running = True
        self.is_scanning = False
        self.discovered_devices: Dict[str, str] = {}  # Map "Name (MAC)" -> MAC Address

        # UI Initialization
        self.title("Squeezer GUI with Serial")
        # self.geometry("1280x800")
        self.attributes('-zoomed', True)
        # self.state('zoomed')
               
        # Track all dynamically generated preset buttons for mass state tracking
        self.macro_buttons = []
            
        # Setup clean closure protocols
        self.protocol("WM_DELETE_WINDOW", self.close_app)        
       
        self.build_connection_controls()
        self.build_terminal_frame()
        self.build_macro_frame()
        self.build_manual_transmit_frame()

    def build_connection_controls(self):
        """Builds the connection controls panel."""
            # --- 1. Connection Controls Panel ---
        top_frame = tk.Frame(self, relief='groove',highlightbackground="blue",
        highlightcolor="blue", highlightthickness=4,borderwidth = 5)        
        top_frame.pack(fill=tk.X,padx=10, pady=10)
        top_frame.columnconfigure(0, weight=1)
        top_frame.columnconfigure(1, weight=1)
        top_frame.columnconfigure(2, weight=1)

        self.ser_stat_lbl = ttk.Label(top_frame, text="Serial:Disc")
        self.ser_stat_lbl.grid(row=0, column=0, sticky ='n')
        
        self.ble_stat_lbl = ttk.Label(top_frame, text="BLE:Disc")
        self.ble_stat_lbl.grid(row=1, column=0, sticky ='n')
        
        self.off_btn = ttk.Button(top_frame,text="GoodBye",
            command=lambda: asyncio.create_task(self.send_ble('X:'))    )
        #self.scan_btn.pack(side=tk.TOP, anchor='w',)
        self.off_btn.grid(row=2, column=0, sticky ='n')
        
#         self.disconnect_btn = ttk.Button(top_frame,text="Disconnect",state=tk.DISABLED, command=lambda: asyncio.create_task(self.send_ble('R:',0.1)))
        
# #         self.disconnect_btn.pack(side=tk.TOP, anchor='w')
#         self.disconnect_btn.grid(row=2, column=0, sticky ='n')
        # self.no_device_lbl = ttk.Label(top_frame, text="No Device")
        # self.no_device_lbl.grid(row=2, column=0, sticky ='n')
        
        self.mac_lbl = ttk.Label(top_frame, text="00:00:00:00:00:00")
        self.mac_lbl.grid(row=3, column=0, sticky ='n')
        
        self.HWID_lbl = ttk.Label(top_frame, text="HWID")
        self.HWID_lbl.grid(row=0, column=1, sticky ='n')
        
        self.SWRev_lbl = ttk.Label(top_frame, text="SW Rev")
        self.SWRev_lbl.grid(row=1, column=1, sticky ='n')
        
        self.BatVolts_lbl = ttk.Label(top_frame, text="BattVolts:---")
        self.BatVolts_lbl.grid(row=2, column=1, sticky ='n')
        
        self.BatPcnt_lbl = ttk.Label(top_frame, text="BattPcnt:---")
        self.BatPcnt_lbl.grid(row=3, column=1, sticky ='n')
                
        self.HF_lbl = ttk.Label(top_frame, text="HF:NN.MM", font=("Helvetica", 16, "bold"))
        self.HF_lbl.grid(row=0, column=2, sticky ='n')
        
        self.SF_lbl = ttk.Label(top_frame, text="SF:NN.MM", font=("Helvetica", 16, "bold"))
        self.SF_lbl.grid(row=1, column=2)
        
        self.delta_lbl = ttk.Label(top_frame, text="Delta:--.--", font=("Helvetica", 16, "bold"))
        self.delta_lbl.grid(row=2, column=2)
        
        self.TGT_lbl = ttk.Label(top_frame, text="TGT:NN.MM", font=("Helvetica", 16, "bold"))
        self.TGT_lbl.grid(row=3, column=2) 
                   
    #2a------ Terminal Frame
    def build_terminal_frame(self):
        """Builds the terminal frame for displaying received data."""
        
        middle_frame = ttk.LabelFrame(self, text=" TX/RX ", labelanchor = 'n',relief ='raised', borderwidth=5)
        middle_frame.pack(fill=tk.X, expand=True, padx=10, pady=5)

        self.terminal = tk.Text(middle_frame, wrap=tk.WORD, state=tk.DISABLED, bg="grey10", relief="raised", bd=5,
                                fg="#00ff00", font=("Consolas", 10, 'bold'))
        # self.terminal.pack(side = tk.LEFT,fill=tk.BOTH, expand=True, padx=5, pady=5)
        middle_frame.grid_rowconfigure(0, weight=1)
        middle_frame.grid_columnconfigure(0, weight=1)
        self.terminal.grid(row=0, column=0, sticky='nsew')
        
        #2b-----calib frame        
        # calib_frame = ttk.LabelFrame(self, style="Custom.TLabelframe",text="Calibration Frame", labelanchor ='n')
        calib_frame = tk.LabelFrame(
        middle_frame, text="Calibration Frame", labelanchor="n",
        bg="#f0f0f0", fg="magenta",
        font=("Helvetica", 16, "bold"),
        borderwidth=8, relief="raised",
        highlightbackground="red", highlightthickness=2,
        )
        # calib_frame.pack(side = tk.LEFT, fill=tk.BOTH, expand=True, padx=10, pady=5)
        calib_frame.grid_rowconfigure(0, weight=1)
        calib_frame.grid_columnconfigure(0, weight=1)
        calib_frame.grid(row=0, column=1, sticky='nsew', padx=10, pady=5)
        CalCkframe = ttk.Frame(calib_frame, relief="sunken")
        CalCkframe.grid(row=0, column=0, padx=20, sticky='nsew')
#         self.calib_lbl = tk.Text(calib_frame, wrap=tk.WORD, state=tk.DISABLED, bg="light blue", relief="raised", bd=5,
#                                 fg="#00ff00", font=("Consolas", 10, 'bold'))
#         self.calib_lbl.pack(padx=5, pady=5)
        self.CalCk_lbl = tk.Label(CalCkframe, text="UnCalibrated", fg='red', bg = 'white',font=("Helvetica", 16, "bold"))
        self.CalCk_lbl.pack(side=tk.LEFT)

        self.calib_CalCk_btn = ttk.Button(
            CalCkframe,
            style="Warning.TButton",
            text=" Calib?",
            # command=lambda: asyncio.create_task(self.send_ble('C:'+f"{self.SFVal:.2f}"))
            command = lambda: self.SndMacroCmd('C:'+f"{self.SFVal:.2f}"))                   
        self.calib_CalCk_btn.pack(side= tk.RIGHT,padx=5)
        self.calibtare_lbl=tk.Label(CalCkframe, text="Tare\n----", bg='pink',fg='blue', font=("Helvetica", 16, "bold"))
        self.calibtare_lbl.pack(side=tk.RIGHT, padx=5, pady=5)

        
        calibhdr_frame = ttk.Frame(calib_frame,relief ='raised',borderwidth=15)        
        calibhdr_frame.grid(row=1, column=0, sticky='nsew', padx=10, pady=10)
        
        self.autocal_start_lbl=tk.Label(calibhdr_frame,font =('Arial',16,'bold'), text="Start\n(lbs)", bg='light green',fg='magenta')
        self.autocal_start_lbl.grid(row=0, column=0, sticky='w', padx=5, pady=1)
        self.autocal_start_ent = tk.Entry(calibhdr_frame, width =5,font=("Helvetica", 16, "bold"))
        self.autocal_start_ent.insert(0,'20')
        self.autocal_start_ent.grid(row=1, column=0, sticky='w', padx=5, pady=1)
        
        self.autocal_step_lbl=tk.Label(calibhdr_frame, font = ('Arial',16, 'bold'), text="Step\n(lbs)", bg='pink',fg='blue')
        self.autocal_step_lbl.grid(row=0, column=2, sticky='w', padx=5, pady=5)
        self.autocal_step_ent = tk.Entry(calibhdr_frame, width =5,font=("Helvetica", 16, "bold"))
        self.autocal_step_ent.insert(0,'20')
        self.autocal_step_ent.grid(row=1, column=2, sticky='w', padx=5, pady=5)
        
        self.autocal_numstep_lbl=tk.Label(calibhdr_frame, text="Num\nSteps", bg='pink',fg='blue', font=("Helvetica", 16, "bold"))
        self.autocal_numstep_lbl.grid(row=0, column=4, sticky='w', padx=5, pady=5)
        self.autocal_numstep_ent = tk.Entry(calibhdr_frame, width =5,font=("Helvetica", 16, "bold"))
        self.autocal_numstep_ent.insert(0,'3')
        self.autocal_numstep_ent.grid(row=1, column=4, sticky='w', padx=5, pady=5)    

        self.calib_UP_btn = ttk.Button(
            calibhdr_frame,
            style="WarningGN.TButton",
            text=" UP",
            # command=lambda: asyncio.create_task(self.send_ble('C:'+f"{self.SFVal:.2f}"))
            command = lambda: self.Force_UPorDown("UP"))                   
        self.calib_UP_btn.grid(row=0, column=5, sticky='w', padx=5, pady=5)    

        self.calib_DOWN_btn = ttk.Button(
            calibhdr_frame,
            style="WarningGN.TButton",
            text=" DOWN",
            # command=lambda: asyncio.create_task(self.send_ble('C:'+f"{self.SFVal:.2f}"))
            command = lambda: self.Force_UPorDown("DOWN"))                   
        self.calib_DOWN_btn.grid(row=1, column=5, sticky='w', padx=5, pady=5)

        self.calib_STOP_btn = ttk.Button(
            calibhdr_frame,
            style="WarningGN.TButton",
            text="STOP\nAUTO",
            # command=lambda: asyncio.create_task(self.send_ble('C:'+f"{self.SFVal:.2f}"))
            command = lambda: self.Force_UPorDown("STOP"))                   
        self.calib_STOP_btn.grid(row=1, column=9, sticky='w', padx=5, pady=5)
        
        self.calib_snglpt_btn = ttk.Button(
            calibhdr_frame,
            # style="Warning.TButton",
            text=" SP \nCal ",
            # command=lambda: asyncio.create_task(self.send_ble('C:'+f"{self.SFVal:.2f}"))
            command = lambda: self.SndMacroCmd('C:'+f"{self.SFVal:.2f}"))                   
        self.calib_snglpt_btn.grid(row=0, column=7, sticky='w', padx=5, pady=5)

        self.calib_mpstart_btn = ttk.Button(
            calibhdr_frame,
            # style="Warning.TButton",
            text=" MP \nStart",
            # command=lambda: asyncio.create_task(self.send_ble('C:'+f"{self.SFVal:.2f}"))
            command = lambda: self.SndMacroCmd('CS:'+f"{self.SFVal:.2f}"))                   
        self.calib_mpstart_btn.grid(row=0, column=8, sticky='w', padx=5, pady=5)

        self.calib_multipt_btn = ttk.Button(
            calibhdr_frame,
            # style="Warning.TButton",
            text=" MP \n Mid  ",
            # command=lambda: asyncio.create_task(self.send_ble('C:'+f"{self.SFVal:.2f}"))
            command = lambda: self.SndMacroCmd('CM:'+f"{self.SFVal:.2f}"))                   
        self.calib_multipt_btn.grid(row=1, column=8, sticky='w', padx=5, pady=5)
        
        self.calib_mpend_btn = ttk.Button(
            calibhdr_frame,
#             style="Warning.TButton",
            text=" MP \n END ",
            command=lambda: self.SndMacroCmd('CE:'+f"{self.SFVal:.2f}"),
        )
        self.calib_mpend_btn.grid(row=2, column=8, sticky='w', padx=5, pady=5)         

        self.calib_Auto_btn = ttk.Button(
            calibhdr_frame,
            style="WarningRD.TButton",
            # width=20,
            text="Auto\nCal ",
            # command = lambda: self.SndMacroCmd('C:'+f"{self.SFVal:.2f}"))   
            command = lambda: self.start_auto_cal())                
        self.calib_Auto_btn.grid(row=0, column=9, sticky='w', padx=5, pady=5)
        
        calibdata_frame = ttk.LabelFrame(calib_frame, labelanchor = 'n',text = 'calib data',style='Custom.TLabelframe',)        
        # calibdata_frame.pack(fill = tk.X, padx=2, pady=2)
        calibdata_frame.grid(row=2, column=0, sticky='nsew', padx=2, pady=2)
        
        # 2. Define Columns
        # Use internal IDs for code management; these do not have to be the text
        columns = ("CalPt","CalWt", "CalVal")

        # 3. Create Treeview Widget        
        self.table = ttk.Treeview(calibdata_frame, columns=columns, show="headings", selectmode="browse")
                
        sqfont = tkfont.Font(root=self, font="TkDefaultFont")
        #to calculate column width based on font size

        # 4. Define Headings (What the user sees at the top)
        self.table.heading("CalPt", text="CalPt")
        self.table.heading("CalWt", text="CalWt")
        self.table.heading("CalVal", text="CalVal")
        
        # 5. Define Column Properties
        # anchor="w" aligns text left (West), "center" aligns center
        self.table.column("CalPt", width=sqfont.measure('CalPt ')+10, minwidth=1, anchor="center")
        self.table.column("CalWt", width=sqfont.measure('123.456')+10, minwidth=1, anchor="center")
        self.table.column("CalVal", width=sqfont.measure('12345.5678')+10, minwidth=1, anchor="center")

        ncalpts=10  #desired number of elements
        # data_list = [(str(i), str(i * 20 + 10), "{:.2f}".format(10000+random.uniform(-1000,1000))) for i in range(ncalpts)]
        data_list = [(str(i), 'nn.mm', 'xxxx.yy') for i in range(ncalpts)]
        # "show='headings'" hides the default hierarchical first column (tree arrow)
        # data_list = ['-', '---', '----']  # initialize an empty list for calibration data
        for row in data_list:
            self.table.insert("", tk.END, values=row)

        # 7. Add a Scrollbar
        scrollbar = ttk.Scrollbar(calibdata_frame, orient=tk.VERTICAL, command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)

        # 8. Pack layout elements
        self.table.grid(row=0, column=0, sticky = 'n')
        scrollbar.grid(row=0,column=1,sticky='ns')
        
        self.caldelta_lbl=tk.Label(calibdata_frame, text="Delta", bg='ivory',fg='magenta')
        self.caldelta_lbl.grid(row = 0, column = 2, sticky = 'n', padx=(15,0))

        self.caldelta_val=tk.Label(calibdata_frame, text="---", bg='ivory',fg='magenta')
        self.caldelta_val.grid(row = 0, column = 3, sticky = 'n', padx=(0,15))        
        
    def build_macro_frame(self):
        """Builds the macro commands panel."""
        # --- 3. MULTIPLE SEND BUTTONS PANEL (Macros) ---
        macro_frame = ttk.LabelFrame(self,  text=" Macro Commands ")
        macro_frame.pack(fill=tk.X, expand=True, padx=10, pady=5)

        # Mapping: {"Button Label": "Data to Send"}
        presets = {
            "Batt %": "bp:?",
            'Batt V':'BV:?',
            "Tare": "TR:?",
            "CalCk": "C?:?",
            "HWID": "HW:?",
            "SW Rev":"R:?",
            "TBD1":"12345",
            "TBD2":"67890",
            "TBD3":"ABCDE"
        }

        # Dynamically loop and instantiate macro buttons
        for label, command_string in presets.items():
            # if command_string.startswith("C:"):
            #     for item in self.table.get_children():
            #         self.table.delete(item)
            btn = ttk.Button(
                macro_frame,
                text=label,
                state=tk.DISABLED,
                # Pass the unique command payload through lambda into our scheduler
                command=lambda cmd=command_string: self.SndMacroCmd(cmd),
            )

            btn.pack(side=tk.LEFT,expand=True)
            self.macro_buttons.append(btn)

    def Force_UPorDown(self, direction):
        """Forces the motor to move up or down based on the direction parameter."""
        # logging.info(f"Force_UPorDown called with direction: {direction}")
        # logging.info(f"Current UP button text: {self.calib_UP_btn.cget('text')}")
        # logging.info(f"Current DOWN button text: {self.calib_DOWN_btn.cget('text')}")
        # logging.info(f"Current STOP button text: {self.calib_STOP_btn.cget('text')}")
        if direction=="UP":
            if self.calib_UP_btn.cget("text").strip() == "UP":
                logging.info("Forcing motor UP")
                self.calib_DOWN_btn.configure(style="WarningGN.TButton", text="DOWN")
                self.calib_UP_btn.configure(style="WarningRD.TButton", text="STOP")
                self.control_motor(10.0)
                return        
            elif self.calib_UP_btn.cget("text").strip() == "STOP":
                logging.info("Stopping motor from UP")
                self.calib_UP_btn.configure(style="WarningGN.TButton", text="UP")
                self.calib_DOWN_btn.configure(style="WarningGN.TButton", text="DOWN")
                self.control_motor(0.0)
                return

        elif direction=="DOWN":
            if self.calib_DOWN_btn.cget("text").strip() == "DOWN":
                logging.info("Forcing motor DOWN")
                self.calib_UP_btn.configure(style="WarningGN.TButton", text="UP")
                self.calib_DOWN_btn.configure(style="WarningRD.TButton", text="STOP")
                self.control_motor(-10.0)
                return
            elif self.calib_DOWN_btn.cget("text").strip() == "STOP":
                logging.info("Stopping motor from DOWN")
                self.calib_UP_btn.configure(style="WarningGN.TButton", text="UP")
                self.calib_DOWN_btn.configure(style="WarningGN.TButton", text="DOWN")
                self.control_motor(0.0)
                return
        elif direction=="STOP":
            logging.info("Stopping motor from STOP")
            if self.auto_task and not self.auto_task.done():
                self.auto_task.cancel()
                self.TGT_lbl.config(text="TGT:Aborted")
                logging.info("AutoSendLoop aborted by STOP")
            self.auto_task = None
            self.calib_UP_btn.configure(style="WarningGN.TButton", text="UP")
            self.calib_DOWN_btn.configure(style="WarningGN.TButton", text="DOWN")
            self.calib_STOP_btn.configure(style="WarningGN.TButton", text="STOP")
            self.control_motor(0.0)
            return
            
    def SndMacroCmd(self, command_string):
        """Clears all entries from the calibration table."""
        logging.info(f"Sending macro command: {command_string}")        
        asyncio.create_task(self.send_ble(command_string))
        
        # --- 4. Manual Transmit Panel ---
    def build_manual_transmit_frame(self):
        """Builds the manual transmit panel."""
        bottom_frame = ttk.LabelFrame(self, text=" Manual Custom Send (RX) ")
        bottom_frame.pack(fill=tk.X, padx=10, pady=10)

        self.input_entry = ttk.Entry(bottom_frame)
        self.input_entry.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5, pady=5)
        self.input_entry.bind("<Return>", lambda event: asyncio.create_task(self.send_manual_input()))

        self.send_btn = ttk.Button(
            bottom_frame,
            text="Send String",
            state=tk.DISABLED,
            command=lambda: asyncio.create_task(self.send_manual_input()),
        )
        self.send_btn.pack(side=tk.RIGHT, padx=5, pady=5)

    def start_auto_cal(self):
        """Start AutoSendLoop as a cancellable task; ignore if one is already running."""
        if self.auto_task and not self.auto_task.done():
            logging.info("AutoSendLoop already running; ignoring start")
            return
        self.auto_task = asyncio.create_task(self.AutoSendLoop(5))

    async def AutoSendLoop(self):
        for i in range(int(self.autocal_numstep_ent.get())):
            start = float(self.autocal_start_ent.get())
            step = float(self.autocal_step_ent.get())
            value = start + i * step
            # command_string = f"SET:{value}"
            # await self.send_ble(command_string)
            logging.info(f"AutoSendLoop: step = {i}, start = {start}, ,step = {step}, Sending value {value}")
            self.TGT_lbl.config(text=f"TGT:{value}")
            
            # Wait until abs(delval) <= 1
            timeout = 60  # max 60 seconds to wait
            start_time = asyncio.get_event_loop().time()
            while True:
                try:
                    scaleval = float(self.SF_lbl.cget("text").split(':')[1])
                    tgtval = float(self.TGT_lbl.cget("text").split(':')[1])
                    delval = -(scaleval-(tgtval))
                    logging.info(f"AutoSendLoop: Current delta from SF to TGT {delval:.2f}")
                    
                    # Control motor based on delval
                    self.control_motor(delval, max_duty=100.0)
                    
                except (IndexError, ValueError):
                    delval = float('inf')
                
                if abs(delval) <= 1 and scaleval >= 1:
                # <= 5 for testing; hard to hit within one manually; scale has to be >0 to avoid accepting an invalid reading
                # Stop motor when target is reached
                    logging.info(f"ASndLp: Delta {delval:.2f} is within tolerance (<=1), scale {scaleval:.2f}, tgt {tgtval:.2f}")
                    self.control_motor(0)
                    logging.info("ASndLp: Waiting 10 seconds for scale to settle; scaleval: {:.2f}".format(scaleval))
                    self.log_to_ui(f'AutoSendLoop: Waiting 10 seconds for scale to settle; scaleval: {scaleval:.2f}')
                    await asyncio.sleep(3.0) 
                    # let it settle before sending the calibration command  
                    # test numbers again. 
                    scaleval = float(self.SF_lbl.cget("text").split(':')[1])
                    logging.info(f"ASndLp: Reading scale value after settling: {scaleval:.2f}")
                    delval = -(scaleval - tgtval)
                    logging.info(f"ASndLp: Delta {delval:.2f} is <=1,scale {scaleval:.2f}, tgt {tgtval:.2f}")
                    if i==0:
                        self.SndMacroCmd('CS:'+f"{self.SFVal:.2f}")
                        logging.info(f"AutoSendLoop: Sent CS command with SFVal {self.SFVal:.2f}\n")
                        self.log_to_ui(f"AutoSendLoop: Sent CS command with SFVal {self.SFVal:.2f}")
                        # self.table.insert("",0, values=[self.SFVal])

                    elif i == int(self.autocal_numstep_ent.get()) - 1:
                        self.SndMacroCmd('CE:'+f"{self.SFVal:.2f}")
                        logging.info(f"AutoSendLoop: Sent CE command with SFVal {self.SFVal:.2f}\n")
                        self.log_to_ui(f"AutoSendLoop: Sent CE command with SFVal {self.SFVal:.2f}")
                        # self.table.insert("",i, values=[self.SFVal])
                    else:
                        self.SndMacroCmd('CM:'+f"{self.SFVal:.2f}")
                        logging.info(f"\nAutoSendLoop: Sent CM command with SFVal {self.SFVal:.2f}\n")
                        self.log_to_ui(f"AutoSendLoop: Sent CM command with SFVal {self.SFVal:.2f}")
                        # self.table.insert("",i, values=[self.SFVal])

                    # break
                    logging.info(f'[AutoSndLp]interation i ={i}')
                    await asyncio.sleep(3.0)  # small delay to avoid starting during calib; calib takes time
                    break
                
                # Check timeout
                elapsed = asyncio.get_event_loop().time() - start_time
                if elapsed > timeout:
                    logging.warning(f"AutoSendLoop: Timeout waiting for delta to settle (current: {delval:.2f})")
                    # Stop motor on timeout
                    self.control_motor(0)
                    break
                
                # Run once per new serial sample (~200ms); 0.5s fallback keeps the timeout check alive if data stalls
                self.serial_sample_evt.clear()
                try:
                    await asyncio.wait_for(self.serial_sample_evt.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    pass
            
            # await asyncio.sleep(1)  # delay before next value
        self.TGT_lbl.config(text="TGT:Done")
        # Ensure motor is stopped at the end
        self.control_motor(0)
    
    def log_to_ui(self, message: str):
        """Thread-safe context logging text to UI panel."""
        if not self.is_running:
            return
        self.terminal.config(state='normal')
        self.terminal.insert(tk.END, message + "\n")
        self.terminal.see(tk.END)
        self.terminal.config(state='disabled')
        
    async def ble_supervisor_loop(self):
        """Keeps scanning/connecting in the background; never blocks the UI."""
        logging.info("Starting BLE supervisor loop with continuous scanning...")
        
        try:
            # Reset Bluetooth adapter on startup to clear any stale state from previous sessions
            # Skip sudo methods during startup to avoid password prompts in GUI context
            logging.info("[BLE]: Performing startup Bluetooth adapter reset...")
            await self._reset_bluetooth_adapter(skip_sudo=True)
            await asyncio.sleep(5.0)  # Longer wait for adapter to fully restart after power cycle
            
            # Start continuous scanner that runs for the lifetime of the app
            # This runs in background and builds up discovered_devices list
            scanner = BleakScanner()
            logging.info("[BLE]: Starting background scanner...")
            await scanner.start()
            self.ble_scanner = scanner
            logging.info("[BLE]: Scanner started")
            
            # Give scanner time to discover devices before first connection attempt
            # This also gives BlueZ more time to settle after startup reset
            logging.info("[BLE]: Waiting for initial device discovery...")
            await asyncio.sleep(5.0)
            
            # Track devices we've tried to connect to (to avoid retrying same one immediately)
            # Only try discovered devices with name "Squeezer" - don't use hardcoded fallback MACs
            # (previous fallback MAC was connecting to wrong device)
            tried_macs = set()
            last_tried_clear = time()  # Track when we last cleared tried_macs
            
            while self.is_running:
                try:
                    # If we're already connected, skip connection logic and clear tried list
                    if self.ble_client and self.ble_client.is_connected:
                        tried_macs.clear()  # Reset for next connection attempt
                        last_tried_clear = time()
                        self.ble_reset_after_disconnect = False  # Clear the flag while connected
                        await asyncio.sleep(1)
                        continue
                    
                    # If device just disconnected, trigger adapter reset to clear BlueZ state
                    # This prevents "Operation already in progress" on reconnection attempts
                    if self.ble_reset_after_disconnect:
                        self.ble_reset_after_disconnect = False
                        logging.info("[BLE]: Device disconnected, restarting scan for reconnect")
                        tried_macs.clear()  # Also clear tried MACs to allow immediate retry
                        last_tried_clear = time()
                        # No adapter power cycle: it wipes BlueZ's device cache and the scan session,
                        # so the device is never rediscovered. Just refresh the scanner.
                        try:
                            await scanner.stop()
                        except Exception as e:
                            logging.debug(f"[BLE]: Scanner stop failed: {e}")
                        await asyncio.sleep(0.5)
                        try:
                            await scanner.start()
                        except Exception as e:
                            logging.warning(f"[BLE]: Scanner restart failed: {e}")
                        self.ble_last_connection_attempt = time() - 5.0  # allow retry after ~discovery time
                        continue
                    
                    # Only attempt connection if conditions allow
                    if not self.ble_connection_in_progress:
                        # Get devices from continuous scan (much faster than repeated scans)
                        current_time = time()
                        time_since_attempt = current_time - self.ble_last_connection_attempt
                        time_since_tried_clear = current_time - last_tried_clear
                        
                        # After adapter reset, use much longer debounce to let BlueZ state fully clear
                        # This prevents immediate "Operation already in progress" errors
                        debounce_time = 20.0 if self.ble_adapter_reset_attempted else 5.0
                        
                        # If we set the reset flag but debounce has passed, clear it to allow normal retry interval
                        if self.ble_adapter_reset_attempted and time_since_attempt > debounce_time:
                            logging.debug("[BLE]: Adapter reset debounce complete, allowing normal retry cycle")
                            self.ble_adapter_reset_attempted = False
                            self.ble_last_connection_attempt = current_time  # Reset timer for normal retry
                        
                        # Clear tried list after a longer period to allow retrying all MACs
                        if time_since_tried_clear > 30.0:  # Clear after 30 seconds
                            logging.debug("[BLE]: Clearing tried MACs to allow full retry cycle")
                            tried_macs.clear()
                            last_tried_clear = current_time
                        
                        # Check if debounce has passed
                        if time_since_attempt > debounce_time:
                            # Quick scan of recent devices (non-blocking)
                            devices = scanner.discovered_devices
                            target_mac = None
                            
                            # Only try discovered devices named "Squeezer"
                            for d in devices:
                                if d.name == "Squeezer" and d.address != SCALE_MAC and d.address not in tried_macs:
                                    target_mac = d.address
                                    logging.info(f"[BLE]: Found discovered Squeezer device: {target_mac}")
                                    break
                            
                            # If no Squeezer device is currently discovered, wait for scanner to find it
                            if not target_mac:
                                logging.debug("[BLE]: No Squeezer device found in scan results yet, waiting...")
                            
                            # Attempt connection if we found a device
                            if target_mac:
                                tried_macs.add(target_mac)
                                self.ble_connecting_to_mac = target_mac
                                
                                # Stop the scanner to prevent BlueZ conflicts
                                # ("Operation already in progress" is caused by scanner competing with connect)
                                if self.ble_scanner:
                                    try:
                                        await self.ble_scanner.stop()
                                        logging.debug("[BLE]: Scanner paused for connection attempt")
                                    except Exception as e:
                                        logging.debug(f"[BLE]: Could not pause scanner: {e}")
                                
                                await self.ble_connect_name_direct(target_mac)
                                
                                # Restart scanner only if we successfully connected
                                if self.ble_client and self.ble_client.is_connected:
                                    try:
                                        if self.ble_scanner and self.is_running:
                                            await self.ble_scanner.start()
                                            logging.debug("[BLE]: Scanner resumed after successful connection")
                                    except Exception as e:
                                        logging.debug(f"[BLE]: Could not resume scanner: {e}")
                                # else: scanner remains paused for faster retry on next iteration
                                
                                # Update the timestamp here, after the connection attempt (success or failure)
                                self.ble_last_connection_attempt = time()
                    
                    await asyncio.sleep(0.1)  # Check frequently for new devices
                except Exception as e:
                    logging.error(f"[BLE Supervisor]: Error in loop: {e}")
                    await asyncio.sleep(1)
        finally:
            if self.ble_scanner:
                try:
                    await self.ble_scanner.stop()
                except:
                    pass
            self.ble_scanner = None
            logging.info("BLE supervisor loop ended")
    
    async def _cancel_bluez_connection(self, target_mac: str):
        """Explicitly cancel any pending BlueZ connection operations via DBus."""
        try:
            import subprocess
            # Convert MAC to BlueZ device path format (replace : with _)
            device_path = "dev_" + target_mac.replace(":", "_").upper()
            
            # Try to call the Connect method with a cancel by using the lower-level dbus API
            # This attempts to cancel any in-flight connection operation
            result = subprocess.run(
                ["dbus-send", "--system", "--print-reply",
                 f"/org/bluez/{device_path}",
                 "org.freedesktop.DBus.Properties.Set",
                 "string:org.bluez.Device1",
                 "string:Attempting",
                 "variant:boolean:false"],
                capture_output=True,
                text=True,
                timeout=2.0
            )
            logging.debug(f"[BLE]: DBus cancel result: {result.stdout}{result.stderr}")
        except Exception as e:
            logging.debug(f"[BLE]: DBus cancel failed: {e}")
    
    async def _reset_bluetooth_adapter(self, skip_sudo=False):
        """Reset the Bluetooth adapter to clear all stale state.
        
        Args:
            skip_sudo: If True, skip methods requiring sudo (useful for startup in GUI context)
        """
        try:
            import subprocess
            
            logging.info("[BLE]: Attempting to reset Bluetooth adapter...")
            
            # Try multiple methods to reset, in order of preference
            
            # Method 1: Try hciconfig reset (requires sudo, may not work in non-interactive environment)
            if not skip_sudo:
                try:
                    logging.debug("[BLE]: Attempting hciconfig reset...")
                    result = subprocess.run(
                        ["hciconfig", "hci0", "reset"],
                        capture_output=True,
                        text=True,
                        timeout=5.0
                    )
                    if result.returncode == 0:
                        await asyncio.sleep(2.0)
                        logging.info("[BLE]: Adapter reset via hciconfig successful")
                        return
                    else:
                        logging.debug(f"[BLE]: hciconfig reset failed: {result.stderr}")
                except Exception as e:
                    logging.debug(f"[BLE]: hciconfig reset failed: {e}")
            
            # Method 2: Try restarting bluetoothd without sudo
            try:
                logging.debug("[BLE]: Attempting systemctl restart without sudo...")
                result = subprocess.run(
                    ["systemctl", "--no-ask-password", "restart", "bluetooth"],
                    capture_output=True,
                    text=True,
                    stdin=subprocess.DEVNULL,
                    timeout=5.0
                )
                if result.returncode == 0:
                    await asyncio.sleep(3.0)
                    logging.info("[BLE]: bluetoothd service restarted successfully")
                    return
                else:
                    logging.debug(f"[BLE]: Service restart without sudo failed: {result.stderr}")
            except Exception as e:
                logging.debug(f"[BLE]: Service restart without sudo failed: {e}")
            
            # Method 3: Try with sudo -n (non-interactive, only if not skipped)
            if not skip_sudo:
                try:
                    logging.debug("[BLE]: Attempting service restart with sudo -n...")
                    result = subprocess.run(
                        ["sudo", "-n", "systemctl", "--no-ask-password", "restart", "bluetooth"],
                        capture_output=True,
                        text=True,
                        stdin=subprocess.DEVNULL,
                        timeout=5.0
                    )
                    if result.returncode == 0:
                        await asyncio.sleep(3.0)
                        logging.info("[BLE]: bluetoothd service restarted with sudo")
                        return
                    else:
                        logging.debug(f"[BLE]: sudo restart failed: {result.stderr}")
                except subprocess.TimeoutExpired:
                    logging.debug("[BLE]: sudo restart timed out")
                except Exception as e:
                    logging.debug(f"[BLE]: sudo restart failed: {e}")
            
            # Method 4: Fallback - power cycle the adapter (simpler than rfkill, no sudo needed)
            logging.info("[BLE]: Falling back to adapter power cycle...")
            try:
                result = subprocess.run(
                    ["bluetoothctl", "list"],
                    capture_output=True,
                    text=True,
                    timeout=2.0
                )
                # Parse output to get adapter MAC
                # Output format: "Controller 00:1A:7D:DA:71:13 my-device"
                lines = result.stdout.strip().split('\n')
                if lines and 'Controller' in lines[0]:
                    parts = lines[0].split()
                    if len(parts) >= 2:
                        adapter_mac = parts[1]
                        logging.info(f"[BLE]: Found adapter {adapter_mac}, attempting power cycle")
                        
                        # Power off the adapter
                        subprocess.run(
                            ["bluetoothctl", "power", "off"],
                            capture_output=True,
                            timeout=5.0
                        )
                        await asyncio.sleep(2.0)
                        
                        # Power on the adapter
                        subprocess.run(
                            ["bluetoothctl", "power", "on"],
                            capture_output=True,
                            timeout=5.0
                        )
                        logging.info("[BLE]: Bluetooth adapter power cycle complete")
                        await asyncio.sleep(3.0)
                        return
            except Exception as e:
                logging.debug(f"[BLE]: Power cycle failed: {e}")
            
            logging.warning("[BLE]: All adapter reset methods failed")
                        
        except Exception as e:
            logging.error(f"[BLE]: Failed to reset Bluetooth adapter: {e}")
    
    async def _get_bluez_device_state(self, target_mac: str):
        """Check if BlueZ device has a pending connection operation."""
        try:
            import subprocess
            result = subprocess.run(
                ["bluetoothctl", "info", target_mac],
                capture_output=True,
                text=True,
                timeout=2.0
            )
            output = result.stdout
            
            # Check for key indicators
            has_attempting = "Attempting: yes" in output
            is_connected = "Connected: yes" in output
            
            return {
                "attempting": has_attempting,
                "connected": is_connected,
                "output": output
            }
        except Exception as e:
            logging.debug(f"[BLE]: Failed to query BlueZ state: {e}")
            return {"attempting": False, "connected": False, "output": ""}
    
    async def ble_connect_name_direct(self, target_mac: str):
        """Connects directly to a known MAC address (no discovery needed)."""
        if self.ble_connection_in_progress:
            logging.debug("[BLE]: Connection attempt already in progress; skipping")
            return
        
        self.ble_connection_in_progress = True
        try:
            logging.info(f"[BLE]: Connecting directly to {target_mac}")
            
            # Check BlueZ device state
            state = await self._get_bluez_device_state(target_mac)
            if state["attempting"]:
                logging.warning("[BLE]: BlueZ device has pending connection attempt, waiting before retry")
                await asyncio.sleep(1.0)
                # Try to cancel by disconnecting
                try:
                    import subprocess
                    subprocess.run(
                        ["bluetoothctl", "disconnect", target_mac],
                        capture_output=True,
                        timeout=2.0
                    )
                except:
                    pass
                await asyncio.sleep(0.5)
            
            # Minimal cleanup: only disconnect if we have an active connection
            # Don't try to remove or manipulate BlueZ state
            if self.ble_client:
                old_client = self.ble_client
                self.ble_client = None  # makes any late notification from it get ignored
                try:
                    # Always disconnect: releases the old client's D-Bus connection and
                    # notify subscription even if it already looks disconnected.
                    await asyncio.wait_for(old_client.disconnect(), timeout=5.0)
                except Exception as e:
                    logging.debug(f"[BLE]: Error disconnecting old client: {e}")
            
            # Short delay for BlueZ to clear the disconnect
            await asyncio.sleep(0.3)
            
            # Pre-connect using bluetoothctl to establish LE connection quickly
            # This avoids Bleak's internal service discovery which triggers device disconnect
            logging.info(f"[BLE]: Pre-connecting with bluetoothctl...")
            # Only disconnect if device is already connected (stuck state recovery)
            # Otherwise, let Bleak connect to a fresh device
            try:
                import subprocess
                # Check if device is stuck in "connected" state
                info_result = subprocess.run(
                    ["bluetoothctl", "info", target_mac],
                    capture_output=True,
                    text=True,
                    timeout=5.0
                )
                
                # If device shows "Connected: yes", disconnect it to clear the stuck state
                if "Connected: yes" in info_result.stdout:
                    logging.debug(f"[BLE]: Device stuck in 'connected' state, disconnecting to clear...")
                    disc_result = subprocess.run(
                        ["bluetoothctl", "disconnect", target_mac],
                        capture_output=True,
                        text=True,
                        timeout=5.0
                    )
                    await asyncio.sleep(1.0)  # Wait for disconnect to complete
                    logging.debug(f"[BLE]: Device cleared from stuck state")
                else:
                    logging.debug(f"[BLE]: Device not stuck, proceeding with fresh connection")
            except Exception as e:
                logging.debug(f"[BLE]: State check/clear failed (non-fatal): {e}")
            
            # Now try to establish connection via Bleak
            # Create Bleak client
            logging.info(f"[BLE]: Creating BleakClient for {target_mac}")
            new_client = BleakClient(target_mac, disconnected_callback=self.on_nus_disconnect)
            self.ble_client = new_client
            
            # Mark that we're in the connection handshake phase (5 second window)
            # During this time, we suppress disconnect logging as it's device firmware behavior
            self.ble_connection_handshake_start = time()
            
            # Connect 
            logging.info(f"[BLE]: Calling BleakClient.connect()")
            await self.ble_client.connect(timeout=20.0)
            
            logging.info(f"[BLE]: Connected to '{target_mac}'")
            
            # Handshake phase is complete; allow normal disconnect logging
            self.ble_connection_handshake_start = None
            
            # CRITICAL: Start notifications IMMEDIATELY to prevent device from closing idle connection
            # Device firmware appears to close connections immediately if no activity
            try:
                logging.info("[BLE]: Starting notifications immediately...")
                def _notify_cb(sender, data, _client=new_client):
                    # Drop notifications from any stale client left over from an earlier connection
                    if _client is self.ble_client:
                        self.on_ble_notification(sender, data)
                await new_client.start_notify(NUS_TX_UUID, _notify_cb)
                logging.info("[BLE]: Notifications started successfully")
            except Exception as e:
                logging.warning(f"[BLE]: Could not start notifications: {e}")
                # Non-fatal - try to continue
            
            # Log discovered services (Bleak already cached them during connect)
            # Don't call get_services() again - we already have them
            logging.info("[BLE]: Connection established, notifications running")
            try:
                services = self.ble_client.services
                if services:
                    logging.info(f"[BLE]: Found {len(list(services))} GATT services")
                else:
                    logging.debug("[BLE]: No cached services available yet")
            except Exception as e:
                logging.debug(f"[BLE]: Could not access cached services: {e}")
            
            self.log_to_ui(f"[BLE]: Connected and started notifications")
            self.set_widgets_state(tk.NORMAL)  # Wake up all buttons
            self.ble_stat_lbl.config(text="BLE:Connected.")
            self.mac_lbl.configure(text=target_mac)
            
            # Reset failure counters on successful connection
            self.ble_consecutive_failures = 0
            self.ble_adapter_reset_attempted = False
            self.ble_connecting_to_mac = None
            
            # Send initial query commands
            asyncio.create_task(self.send_ble("HW:?"))
            await asyncio.sleep(0.5)
            asyncio.create_task(self.send_ble("R:?"))
            await asyncio.sleep(0.5)
            asyncio.create_task(self.send_ble("BV:?"))
            await asyncio.sleep(0.5)
            asyncio.create_task(self.send_ble("BP:?"))
            await asyncio.sleep(0.5)
            asyncio.create_task(self.send_ble("C?:?"))
            await asyncio.sleep(0.5)
            asyncio.create_task(self.send_ble("TR:?"))
            await asyncio.sleep(0.5)
            
        except Exception as e:
            logging.error(f"[BLE]: Connection failed: {e}")
            self.ble_consecutive_failures += 1
            logging.warning(f"[BLE]: Consecutive failures: {self.ble_consecutive_failures}")
            
            self.ble_client = None
            self.mac_lbl.configure(text="00:00:00:00:00:00")
            
            # If we've failed 3+ times with "Operation already in progress", reset the adapter
            if self.ble_consecutive_failures >= 3 and "InProgress" in str(e) and not self.ble_adapter_reset_attempted:
                logging.warning("[BLE]: Too many 'Operation already in progress' errors, attempting Bluetooth adapter reset")
                self.ble_adapter_reset_attempted = True
                await self._reset_bluetooth_adapter(skip_sudo=True)
                # Reset failure counter after adapter reset
                self.ble_consecutive_failures = 0
            
            # Don't immediately clear the MAC - keep it set so supervisor doesn't retry too fast
            # The supervisor will reset it after the debounce window expires
        finally:
            self.ble_connection_in_progress = False
    
    async def ble_connect_name(self, name: str):
        """Connects to a BLE device by its advertised name (fallback, does full discovery)."""
        if self.ble_connection_in_progress:
            logging.debug("[BLE]: Connection attempt already in progress; skipping")
            return
        
        self.ble_connection_in_progress = True
        try:
            logging.info(f"[BLE]: Discovering device '{name}'...")
            target_mac = None
            # Use a shorter timeout for discovery since device should be nearby
            devices = await BleakScanner.discover(timeout=3.0)
            for d in devices:
                if d.name == name:
                    target_mac = d.address
                    if target_mac != SCALE_MAC:
                        logging.info(f"[BLE]: Found '{name}' at {target_mac}")
                        break
                    else:
                        logging.info(f"[BLE]: Ignored '{name}' at {target_mac} (matches SCALE_MAC)")
                        target_mac = None
            
            if target_mac:
                await self.ble_connect_name_direct(target_mac)
            else:
                logging.warning(f"[BLE]: Device '{name}' not found after discovery")
                self.mac_lbl.configure(text="00:00:00:00:00:00")
        except Exception as e:
            logging.error(f"[BLE]: Discovery failed: {e}")
            self.mac_lbl.configure(text="00:00:00:00:00:00")
        finally:
            self.ble_connection_in_progress = False

   

    async def connect_serial(self):
        """Connects to the background Serial line."""
        if serial_asyncio is None:
            message = "serial_asyncio is unavailable; serial connection skipped."
            self.log_to_ui(f"[Serial Error]: {message}")
            self.ser_stat_lbl.config(text="Serial unavailable")
            return

        try:
            self.ser_reader, self.ser_writer = await serial_asyncio.open_serial_connection(
                url=self.serial_port, baudrate=115200
            )
            self.log_to_ui(f"[Serial]: Connected safely to {self.serial_port}")
            self.serial_read_task = asyncio.create_task(self.read_serial_loop())
            self.ser_stat_lbl.config(text="Serial:Connected")
        except Exception as e:
            self.log_to_ui(f"[Serial Error]: Connection failed: {e}")
            self.ser_stat_lbl.config(text="Sys: Serial init failed.")

    async def read_serial_loop(self):
        """Reads characters streaming from the USB serial device."""
        logging.info(f"[RX-Ser]: self.is_running={self.is_running}; ready for data...")
        while self.is_running and self.ser_reader:
            
            try:
                line = await self.ser_reader.readline()
                # logging.info(f"[RX-Ser]: raw line: {line}")
                if not line:
                    break
                ser_line = line.decode('utf-8', errors='ignore').strip()
                # logging.info(f"[RX-Ser]: {ser_line}")
                # self.log_to_ui(f"[RX-Ser]: {ser_line}")
                if ser_line.find('HF') == -1:
                    self.log_to_ui(f"[RX-Ser]: {ser_line}")
                    # logging.info(f"[RX-Ser]: non-HF data: {ser_line}")
                else:  
                    ser_split= ser_line.split(':')
                    if(len(ser_split) < 2):
                        logging.warning(f"[RX-Ser]: Malformed HF data: {ser_line}")
                        break
                        
                    # logging.info(f"[RX-Ser]: HF data: {ser_split}")
                    # self.log_to_ui(f"[RX-Ser]: HF data: {ser_split}")
                    delval=format(float(ser_split[2])-self.HFVal, '.2f')
                    self.delta_lbl.config(text='Delta:'+str(delval))
                    self.SFVal=float(ser_split[2])
                    self.SF_lbl.config(text='SF:'+ser_split[2])
                    self.serial_sample_evt.set()  # wake AutoSendLoop for this new sample
                    # self.log_to_ui(f"[RX-Ser]: HF data: HF:{self.HFVal}:SF:{self.SFVal}")
            except asyncio.CancelledError:
                logging.info("[RX-Ser]: CancelledError received, breaking loop.")
                break
            except Exception as e:
                logging.error(f"[RX-Ser]: Exception: {e}")
                self.log_to_ui(f"[Serial RX Error]: {e}")
                break

        # Loop ended (EOF/error): mark disconnected so serial_supervisor_loop reconnects
        if self.ser_writer:
            try:
                self.ser_writer.close()
            except Exception:
                pass
        self.ser_reader = None
        self.ser_writer = None
        if self.is_running:
            self.log_to_ui("[Serial]: Disconnected")

    async def serial_supervisor_loop(self):
        """Retries the serial connection whenever it is down."""
        while self.is_running:
            if self.ser_reader is None:
                await self.connect_serial()
            await asyncio.sleep(2)
  
    def on_ble_notification(self, characteristic, data: bytearray):
        """Callback processing inbound wireless frames."""
        if not self.is_running:
            return
        decoded_text = data.decode('utf-8', errors='ignore').strip()
        # self.log_to_ui(f"[RX BLE]: {decoded_text}")
        # logging.info(f"Received BLE data: {decoded_text}")
        try:
            # decoded_text = data.decode("utf-8").strip()
            SQzrlist=decoded_text.split(':')
            
            if(SQzrlist[0]!='HF'):
            # logging.info(f"Received Sqzrlist: {SQzrlist} decoded_text: {decoded_text}")
                self.log_to_ui(f"[RX_BLE]: {decoded_text}")
                logging.info(f"[RX-BLE]:non-HF data: {decoded_text}")
            if SQzrlist[0]=='HF':
                self.HF_lbl.config(text=decoded_text)
                splitHF=decoded_text.split(':')
                self.HFVal=float(splitHF[1])
                delval=self.SFVal-self.HFVal
                self.delta_lbl.config(text='Delta:'+format(delval, '.2f'))
            elif SQzrlist[0]=='HW':
                self.HWID_lbl.config(text='HWID:'+SQzrlist[1])
            elif SQzrlist[0]=='BP':
                self.BatPcnt_lbl.config(text='B%:'+SQzrlist[1])
            elif SQzrlist[0]=='BV':
                self.BatVolts_lbl.config(text='BV:'+SQzrlist[1])
            elif SQzrlist[0]=='R':
                self.SWRev_lbl.config(text='SW:'+SQzrlist[1])
            elif SQzrlist[0]=='C?':
                self.CalCk_lbl.config(text='Cal?:'+SQzrlist[1])
            elif SQzrlist[0]=='TR':
                self.calibtare_lbl.config(text='Tare\n'+SQzrlist[1])
            elif SQzrlist[0]=='CS' or SQzrlist[0]=='CM'or SQzrlist[0]=='CE':
                self.calprocess(SQzrlist)
        except UnicodeDecodeError:
            self.log_to_ui(f"[RX Hex]: {data.hex().upper()}")



    def calprocess(self, Cal_List: list[str]):
        """Handles calibration table updates."""
        # Implement calibration logic here
        logging.info(f"Received C: command: Sqzrlist: {Cal_List}")
        Cal_List1=Cal_List[1].split(',')
        # logging.info(f"Parsed C command values: {Cal_List1}")

        if Cal_List[0]=='CS':   # Clear the table if the command is 'CS'
            for item in self.table.get_children():
                self.table.delete(item)        
            self.table.insert("",0, values=Cal_List1)  # Clear table first, then insert at index zero
        else:
            self.table.insert("", Cal_List1[0], values=Cal_List1)  #otherwise, insert at the specified index

        cal_values = [
            float(self.table.set(item, "CalVal"))
            for item in self.table.get_children()
        ]
        # logging.info(f'calvalues = {cal_values}')
        if cal_values:
            smallest = min(cal_values)
            largest = max(cal_values)
            logging.info(f"Min CalValue: {smallest}, MaxCalValue: {largest}")
            self.caldelta_val.config(text=f"{(largest - smallest):.2f}")    


    async def send_serial(self, data: bytes ):
        """Sends data the serial device over USB."""
        if self.ser_writer:
              self.ser_writer.write(data)
              await self.ser_writer.drain()
              self.log_to_ui(f"[TX Serial]: {data.decode().strip()}")    
              
    async def send_ble(self, data: str):
        """Sends data to the BLE device over the Nordic NUS service."""
        logging.info(f"Sending BLE data: {data}")
        if self.ble_client and self.ble_client.is_connected:
            try:
                encoded = (data + "\r\n").encode("utf-8")
                await self.ble_client.write_gatt_char(NUS_RX_UUID, encoded, response=False)
                self.log_to_ui(f"[TX BLE]: {data}")
                logging.info(f"[BLE_TX]: {data}")
                
            except Exception as e:
                self.log_to_ui(f"[BLE TX Error]: {e}")
                logging.error(f"BLE TX Error: {e}")
                
    async def send_manual_input(self):
            """Extracts text out of input bar and routes it directly to send_payload."""
            payload_string = self.input_entry.get()            
            if not payload_string:
                return    
            # logging.info(f"[TX Manual Input]: {payload_string}")
            # await self.send_ble(bytes(payload_string, 'utf-8'), 0.1)
            await self.send_ble(payload_string)            
            if self.is_running:
                self.input_entry.delete(0, tk.END)
                
    async def broadcast_data(self, data: bytes):
        """Sends identical payloads to both interfaces synchronously."""
        if self.ser_writer:
            self.ser_writer.write(data)
            await self.ser_writer.drain()
            self.log_to_ui(f"[TX Serial]: {data.decode().strip()}")
            logging.info(f"[TX Serial]: {data.decode().strip()}")
            
        if self.ble_client and self.ble_client.is_connected:
            try:
                await self.ble_client.write_gatt_char(NUS_RX_UUID, data, response=False)
                self.log_to_ui(f"[TX BLE]: {data.decode().strip()}")
                logging.info(f"[BLE_TX]: {data.decode().strip()}")
            except Exception as e:
                self.log_to_ui(f"[BLE TX Error]: {e}")
                
    def set_widgets_state(self, state):
        """Toggles operational state across manual entry and macro lists cleanly."""
        self.send_btn.config(state=state)
#         print(f" macrobuttons ={self.macro_buttons}")
        for btn in self.macro_buttons:
            btn.config(state=state)
            
    def on_nus_disconnect(self, client):
        if not self.is_running:
            return
        # During connection handshake (first 5 seconds), device may show rapid disconnects
        # as part of BlueZ connection protocol - this is expected and not a real error
        in_handshake = (self.ble_connection_handshake_start and 
                       time() - self.ble_connection_handshake_start < 5.0)
        
        if not in_handshake:
            # Only log real disconnects outside of handshake phase
            if not self.ser_reader:
                self.ser_stat_lbl.config(text="Disconnected ❌")
                self.SF_lbl.configure(text="SF:--.--")
            self.ble_stat_lbl.config(text="Disconnected ❌")
            self.mac_lbl.configure(text="00:00:00:00:00:00")
            self.HF_lbl.configure(text="HF:--.--")
            self.SF_lbl.configure(text="SF:--.--")
            self.delta_lbl.configure(text="Δ:--.--")
            self.log_to_ui("[SYS] BLE Disconnected")
            for item in self.table.get_children():
                self.table.delete(item)
            logging.info("BLE client disconnected.")
            self.set_widgets_state(tk.DISABLED)  # Gray out all macros
        
        # Clear the MAC tracker to allow reconnection attempts
        self.ble_connecting_to_mac = None
        # Trigger adapter reset on next supervisor loop iteration to clear BlueZ state
        # This prevents "Operation already in progress" errors after device disconnect
        self.ble_reset_after_disconnect = True
        

    async def gui_updater_loop(self):
        """Explicit layout pump executing Tkinter frames every 10ms."""
        while self.is_running:
            try:
                self.update()
            except tk.TclError:
                break  # Window destroyed
            await asyncio.sleep(0.01)

    def init_motor_driver(self):
        """Initialize BTS7960 motor driver with pigpio hardware PWM."""
        if pigpio is None:
            logging.warning("pigpio not available; motor driver disabled")
            return
        
        try:
            # Connect to pigpio daemon+-----------------------------
            self.pi = pigpio.pi()
            logging.info("Attempting to connect to pigpio daemon")
            if not self.pi.connected:
                logging.warning("pigpio daemon not running; motor driver disabled")
                self.pi = None
                return
            logging.info("Connected to pigpio daemon")
            # Setup GPIO pins as outputs--++++++++++++++++++++++++++++++++++++++++++
            self.pi.set_mode(BTS7960_IN1, pigpio.OUTPUT)
            self.pi.set_mode(BTS7960_IN2, pigpio.OUTPUT)
            self.pi.set_mode(BTS7960_EN, pigpio.OUTPUT)
            
            self.pi.write(BTS7960_IN1, 0)
            self.pi.write(BTS7960_IN2, 0)
            
            # Initialize hardware PWM on EN pin with 0% duty cycle
            # pigpio uses 0-1000000 for duty cycle (0-100%)
            self.pi.hardware_PWM(BTS7960_EN, BTS7960_PWM_FREQ, 0)
            
            self.motor_enabled = True
            logging.info("BTS7960 motor driver initialized successfully (pigpio hardware PWM)")
        except Exception as e:
            logging.error(f"Failed to initialize motor driver: {e}")
            self.motor_enabled = False
            if self.pi:
                self.pi.stop()
                self.pi = None

    def control_motor(self, delval: float, max_duty: float = 100.0):
        """
        Control motor speed and direction based on delta value using hardware PWM.
        
        Args:
            delval: The delta value (SF - TGT). Positive = forward, Negative = reverse
            max_duty: Maximum PWM duty cycle (0-100)
        """
        if not self.motor_enabled or self.pi is None:
            return
        
        try:
            # Map delval to motor speed
            # Adjust sensitivity factor as needed for your application
            sensitivity = 10.0  # delval units per 1% duty cycle
            # if abs(delval) <=1.0:
            #     sensitivity = 40.0
            # elif abs(delval) <= 5.0:
            #     sensitivity = 20.0
            speed_percent = min(abs(delval) / sensitivity * 100, max_duty)            
            # Convert percentage to pigpio duty cycle (0-1000000)
            pwm_duty = int(speed_percent * 10000)
            # logging.info(f"Calculated PWM duty: {pwm_duty} ({speed_percent:.1f}%) for delval={delval:.2f}")
            
            if delval > 0:  # Forward
                self.pi.write(BTS7960_IN1, 1)
                self.pi.write(BTS7960_IN2, 0)
                # logging.info(f"Motor forward at {speed_percent:.1f}% duty (delval={delval:.2f})")
            elif delval < 0:  # Reverse
                self.pi.write(BTS7960_IN1, 0)
                self.pi.write(BTS7960_IN2, 1)
                # logging.info(f"Motor reverse at {speed_percent:.1f}% duty (delval={delval:.2f})")
            else:  # Stop
                self.pi.write(BTS7960_IN1, 0)
                self.pi.write(BTS7960_IN2, 0)
                pwm_duty = 0
                logging.info("Motor stopped (delval=0)")
            
            # Set hardware PWM duty cycle
            self.pi.hardware_PWM(BTS7960_EN, BTS7960_PWM_FREQ, pwm_duty)
            
        except Exception as e:
            logging.error(f"Error controlling motor: {e}")

    def stop_motor(self):
        """Stop the motor and cleanup pigpio."""
        if not self.motor_enabled or self.pi is None:
            return
        
        try:
            # Stop PWM and set pins to low
            self.pi.hardware_PWM(BTS7960_EN, BTS7960_PWM_FREQ, 0)
            self.pi.write(BTS7960_IN1, 0)
            self.pi.write(BTS7960_IN2, 0)
            
            # Disconnect from pigpio daemon
            self.pi.stop()
            self.pi = None
            
            logging.info("Motor stopped and pigpio cleaned up")
        except Exception as e:
            logging.error(f"Error stopping motor: {e}")

    def close_app(self):
        """Enforces clean execution teardowns."""
        self.is_running = False
        if self.auto_task and not self.auto_task.done():
            self.auto_task.cancel()
        self.stop_motor()
        self.withdraw()

    async def main_lifecycle(self):
        """Application orchestrator sequencing configurations."""
        logging.info("Starting main lifecycle...")
        serial_task = asyncio.create_task(self.serial_supervisor_loop())
        scan_task = asyncio.create_task(self.ble_supervisor_loop())
        # logging.info("BLE supervisor loop started.")
        
        try:
            await self.gui_updater_loop()
            logging.info("GUI updater loop exited.")
        finally:
            self.is_running = False
            self.stop_motor()
            tasks = [scan_task, serial_task]
            if self.serial_read_task:
                tasks.append(self.serial_read_task)
            if self.auto_task:
                tasks.append(self.auto_task)
            for task in tasks:
                task.cancel()
            try:
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for result in results:
                    if isinstance(result, Exception):
                        logging.error("Shutdown task failed: %s", result)
                if self.ser_writer:
                    self.ser_writer.close()
                    self.ser_writer = None
                    self.ser_reader = None
                if self.ble_client and self.ble_client.is_connected:
                    try:
                        await asyncio.wait_for(self.ble_client.disconnect(), timeout=5.0)
                        logging.info("BLE client disconnected.")
                    except TimeoutError:
                        logging.warning("BLE disconnect timed out during shutdown.")
                    except Exception:
                        logging.exception("BLE disconnect failed during shutdown.")
            finally:
                self.destroy()
        logging.info("Main run context safely closed.")
     
      

# ==========================================
# Application Launch Hook
# ==========================================
if __name__ == "__main__":
    # Point this to the reliable USB alias found on your Pi
    USB_SERIAL_PORT = "/dev/ttyUSB0" 
    
    app = AsyncScannerApp(serial_port=USB_SERIAL_PORT)
    
    try:
        logging.info("Launching application...")
        asyncio.run(app.main_lifecycle())
        logging.info("Application exited normally.")
    except KeyboardInterrupt:
        print("Application stopped via terminal.")
