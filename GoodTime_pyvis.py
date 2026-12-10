# -*- coding: utf-8 -*-
"""
Created on Mon Dec 10 15:43:47 2018
Updated for SAROCEMA starting Nov 2024
@authors: tmazzoni, clement raphin
"""
import sys
import os
import os.path as path
import numpy as np
import csv
from PyQt5 import QtCore, QtGui
import PyQt5.QtWidgets as QtW
import pyqtgraph as pg
import json
import logging
from datetime import datetime
import qdarktheme

class MilliVoltAxis(pg.AxisItem):
    """ Y axis that never shows more precision than 1 mV, however far the view is zoomed in """
    def tickStrings(self, values, scale, spacing):
        return [f"{v*scale:.3f}" for v in values]

class GoodTimeWindow(QtW.QMainWindow):
    
    def __init__(self, fileName, commondef = "_goodtime_commondef/241128_SAROC_Commondef.sqi", simulate=False):
        super().__init__()
        
        self.fileName = fileName
        self.config_filename = "config.json"
        self._loadSettings(defaultsettings=True)
        # GoodTime exp parameters (SAROC):
        self.Nchannels = 125

        self.setWindowTitle('goodTime_sequence')
        self._main = QtW.QWidget()
        self.setCentralWidget(self._main)

        color = self._main.palette().color(QtGui.QPalette.Background)
        red, green, blue = color.red()/256, color.green()/256, color.blue()/256
        # self.windowcolor = (red, green, blue)
        # self.windowcolor = self.bgcolor
        self.Desktop = QtW.QDesktopWidget().frameGeometry() # geometry of the Desktop

        self.pausestatus = True
        self.data_arrived = False
        self.data, self.dataplot, self.datatemp = [],[],[]
        self.dtStep = 25e-3 # timestep in ms
        
        # Thread inizialization
        self.goodTime_thread = QtCore.QThread()
        # simulate=True was previously accepted but ignored, so the disk-polling worker ran either way.
        self.simulate = simulate
        self.goodTime_worker = (GoodTimeControlDummy if simulate else GoodTimeControl)(self.fileName)
        self.goodTime_worker.moveToThread(self.goodTime_thread)
        self.goodTime_thread.started.connect(self.goodTime_worker.start)
        self.goodTime_thread.finished.connect(self.goodTime_worker.deleteLater)
        self.goodTime_thread.finished.connect(self.goodTime_thread.deleteLater)
        self.goodTime_worker.goodTimeData.connect(self.update_data)
        self.goodTime_thread.start()
        
        # Canvas
        # antialias=True makes every curve redraw noticeably more expensive during pan/zoom.
        # On slow machines this is the single biggest cost, so it is off by default here.
        pg.setConfigOptions(antialias=False)
        self.canvas = pg.GraphicsLayoutWidget()
        self.canvas.setBackground('k')
        self.ax1 = self.canvas.addPlot(row=0, col=0)
        self.ax1.setAxisItems({'left': MilliVoltAxis(orientation='left')}) # cap tick precision at 1 mV
        self.ax1.setLabel('left', 'Analog', units='V')
        self.ax1.setXRange(0, 1); self.ax1.setYRange(-1, 1)
        self.ax1.showGrid(x=True, y=True, alpha=0.3)
        self.ax2 = self.canvas.addPlot(row=1, col=0)
        self.ax2.setLabel('left', 'Digital')
        self.ax2.setLabel('bottom', 't (ms)')
        self.ax2.setYRange(0, 1)
        self.ax2.showGrid(x=True, y=True, alpha=0.3)
        self.ax2.getAxis('left').setStyle(showValues=False)
        self.ax2.setXLink(self.ax1) # shared x
        # Repositioning every channel label on each intermediate x range change floods the scene
        # with updates while dragging. Coalesce them onto a short single-shot timer instead.
        self._labelXTimer = QtCore.QTimer(self, singleShot=True, interval=30)
        self._labelXTimer.timeout.connect(self._updateLabelX)
        self.ax1.getViewBox().sigXRangeChanged.connect(self._labelXTimer.start) # keep channel labels pinned to the visible left edge
        self.ax1.enableAutoRange(axis='y', enable=True)
        # Digital traces sit at known offsets (0, -1.1, -2.2, ...), so their y range can be computed
        # directly. Autorange would instead rescan every item's bounds on each setData().
        self.ax2.enableAutoRange(axis='y', enable=False)
        # Fix both left axes to the same reserved width so the two plots' x axes line up,
        # even though ax2 shows no tick values and would otherwise claim less space.
        axisWidth = QtGui.QFontMetrics(QtGui.QFont()).horizontalAdvance('-10.000') + 25
        self.ax1.getAxis('left').setWidth(axisWidth)
        self.ax2.getAxis('left').setWidth(axisWidth)
        self._updateRowStretch() # sized from self.checkedDig, already loaded by _loadSettings() above
        self._updateDigitalYRange()
        # self.canvas.setMinimumSize(900, 500)

        # Widgets
        self.startbutton = QtW.QPushButton('Start', checkable=True)
        self.startbutton.toggled.connect(self.start_SeqPlot) # 'clicked' would fire this a second time per click
        self.startbutton.toggled.connect(self.goodTime_worker.setSeqPlotState)
        self.startbutton.setChecked(True)
#        self.tracelabel = QtW.QLabel('0 traces in memory', self)
#        self.tracelabel.setAlignment(Qt.AlignRight | Qt.AlignVCenter) 
#        self.plottracelabel = QtW.QLabel('Plot # traces', self)
#        self.plottracelabel.setAlignment(Qt.AlignRight | Qt.AlignVCenter) 
#        self.numtraceentry = QtW.QSpinBox(self); self.numtraceentry.setFixedWidth(60)
#        self.numtraceentry.setRange(1, 1e7); self.numtraceentry.setSingleStep(1)
#        self.numtraceentry.setValue(10)
        self.resetzoombutton = QtW.QPushButton('Reset Zoom')
        self.resetzoombutton.clicked.connect(self.reset_zoom)
        self.clearbutton = QtW.QPushButton('Clear Plots')
        self.clearbutton.clicked.connect(self.clear_plot)
        self.resetdatabutton = QtW.QPushButton('Update Data')
        self.resetdatabutton.clicked.connect(self.reset_data)
        self.updateCheckbox = QtW.QCheckBox("Auto update")
        self.updateCheckbox.setChecked(False)
        
        # Time offset button
        self.timeoffsetLabel = QtW.QLabel("Time offset (ms):")
        self.timeoffsetSpinbox = QtW.QDoubleSpinBox()
        self.timeoffsetSpinbox.setRange(0, 10e3)
        self.timeoffsetSpinbox.setDecimals(2)
        self.timeoffsetSpinbox.setValue(self.timeoffset)
        
        self.timeoffsetSpinbox.valueChanged.connect(self.change_timeoffset)
        
        # Cursors toggling
        self.cursors_ax1 = pg.LinearRegionItem(values=(800, 1000))
        self.cursors_ax2 = pg.LinearRegionItem(values=(800, 1000))
        self.cursors_ax1.sigRegionChanged.connect(self._move_cursor2)
        self.cursors_ax2.sigRegionChanged.connect(self._move_cursor1)
        self.togglecursorscheckbox = QtW.QCheckBox('Show Cursors')
        self.togglecursorscheckbox.clicked.connect(self._toggle_cursors)
        
        # Cursor label for time diff
        self.cursorlabel = pg.TextItem(text = f"",
                                       color=(255, 255, 255), anchor=(0, 0))
        self.cursorlabel.setFlag(self.cursorlabel.GraphicsItemFlag.ItemIgnoresTransformations)
        self.cursorlabel.setPos(100, 20)
        self.cursorlabel.setParentItem(self.ax1)
        # self.cursorlabel.setPos(np.average(self.cursors_ax1.getRegion()), self.ax1.getV"iewBox().viewRange()[0][1])
        # label.setPos(ax.getViewBox().viewRange()[0][0], y0)
        # ax.addItem(label, ignoreBounds=True) # excluded from autoRange, else the label (tracking the view) and
        # self.ax1.addItem(self.cursorlabel, ignoreBounds=True) # excluded from autoRange, else the label (tracking the view) and
        
        ## Generating list of digital channel numbers
        self.listDig = [k for k in range(self.Nchannels) if self.isDigital(k)]
        
        ## Generating channel names
        self.chNames = self.getlabels(commondef)
        
        ##############
        #### ESTHETICS
        
        # Qt's raster engine has a fast path for 1-pixel-wide pens; thicker pens are stroked as
        # polygons, which is markedly slower on old GPUs/CPUs. Raise this back to 3 if you prefer
        # the thicker look and your machine can afford it.
        self.linewidth = 1
        
        # Color table
        isolumMap = pg.colormap.getFromColorcet('isolum') # perceptually uniform colormap

        def color(channel):
            """ Generates a color for each channel """
            name = self.chNames[channel]
            def hash(name, n = 4, limit = 256):
                sum = 128
                for k in range(n):
                    try:
                        sum += ord(name[k])
                    except IndexError:
                        break
                return float(sum % limit)/limit

            r, g, b, a = isolumMap.map(hash(name), mode='float')
            return (r, g, b)

        def convert_to_style(color):
            r, g, b = color
            return f"{r*255:.0f}, {g*255:.0f}, {b*255:.0f}"
            
        self.colortable = [color(k) for k in range(self.Nchannels)]
        self.colortable_pyqt = [convert_to_style(c) for c in self.colortable]
        
        # Layouts
        self.buttonLayout = QtW.QGridLayout()
        self.buttonLayout.addWidget(self.startbutton,0,0)
        self.buttonLayout.addWidget(self.resetzoombutton,0,1)
#        self.buttonLayout.addWidget(self.plottracelabel,0,1)
#        self.buttonLayout.addWidget(self.numtraceentry,1,1)
        self.buttonLayout.addWidget(self.clearbutton,0,2)
        self.buttonLayout.addWidget(self.resetdatabutton,0,3)
        self.buttonLayout.addWidget(self.updateCheckbox,0,4)
        
        self.buttonLayout.addWidget(self.timeoffsetLabel,0,5)
        self.buttonLayout.addWidget(self.timeoffsetSpinbox,0,6)
        
        self.buttonLayout.addWidget(self.togglecursorscheckbox, 0, 7)
#        self.buttonLayout.addWidget(self.savebutton,0,3)
        self.anaChLabel = QtW.QLabel("Analog channels")
        self.digChLabel = QtW.QLabel("Digital channels")
        self.checkLayoutAna = QtW.QVBoxLayout()
        self.checkLayoutDig = QtW.QVBoxLayout()

        self.checkboxChs = []

        #Initializing checkboxes
        for idx in range(self.Nchannels):

            self.checkboxChs.append(QtW.QCheckBox('Ch' + str(idx).zfill(3) + ':' + self.chNames[idx]))
            if idx in self.checkedChs:
                self.init_plot(idx)
                self.checkboxChs[idx].setChecked(True)

            if  self.chNames[idx] != "Inactive":
                if self.isDigital(idx):
                    self.checkLayoutDig.addWidget(self.checkboxChs[idx])
                else:
                    self.checkLayoutAna.addWidget(self.checkboxChs[idx])
            self.checkboxChs[idx].setStyleSheet('background-color: rgba('+ self.colortable_pyqt[idx] + ', 32 );')
            self.checkboxChs[idx].clicked.connect(self.add_plot) # connect checkboxes click event

        # Right-hand panel: search box + scrollable channel list
        self.channelSearch = QtW.QLineEdit()
        self.channelSearch.setPlaceholderText("Filter channels...")
        self.channelSearch.textChanged.connect(self._filterChannels)

        self.anaChLabel.setStyleSheet('font-weight:bold;')
        self.digChLabel.setStyleSheet('font-weight:bold;')
        channelSeparator = QtW.QFrame()
        channelSeparator.setFrameShape(QtW.QFrame.HLine)
        channelSeparator.setFrameShadow(QtW.QFrame.Sunken)

        channelListWidget = QtW.QWidget()
        channelListLayout = QtW.QVBoxLayout(channelListWidget)
        channelListLayout.addWidget(self.anaChLabel)
        channelListLayout.addLayout(self.checkLayoutAna)
        channelListLayout.addWidget(channelSeparator)
        channelListLayout.addWidget(self.digChLabel)
        channelListLayout.addLayout(self.checkLayoutDig)
        channelListLayout.addStretch(1)

        self.channelScroll = QtW.QScrollArea()
        self.channelScroll.setWidgetResizable(True)
        self.channelScroll.setWidget(channelListWidget)

        rightPanel = QtW.QWidget()
        rightLayout = QtW.QVBoxLayout(rightPanel)
        rightLayout.addWidget(self.channelSearch)
        rightLayout.addWidget(self.channelScroll)
        rightPanel.setMinimumWidth(220)

        # Left-hand panel: plots + control buttons
        leftPanel = QtW.QWidget()
        leftLayout = QtW.QVBoxLayout(leftPanel)
        leftLayout.addWidget(self.canvas)
        leftLayout.addLayout(self.buttonLayout)

        self.mainSplitter = QtW.QSplitter(QtCore.Qt.Horizontal)
        self.mainSplitter.addWidget(leftPanel)
        self.mainSplitter.addWidget(rightPanel)
        self.mainSplitter.setSizes([int(self.Desktop.width()*0.78), int(self.Desktop.width()*0.22)])

        self.vbl = QtW.QVBoxLayout(self._main)
        self.vbl.addWidget(self.mainSplitter)

        self.show() # show main window
        fg = self.frameGeometry()  # geometry of the main window
        cp = QtW.QDesktopWidget().availableGeometry().center() # center point of screen
        fg.moveCenter(cp) # move rectangle's center point to screen's center point
        self.move(fg.topLeft()) # top left of rectangle becomes top left of window centering it
        self.setWindowTitle("GoodTime Python Visualization for SAROCEMA sequences")
        self.showMaximized() # MAKE IT BIG
        
        # Window icon
        app_icon = QtGui.QIcon()
        app_icon.addFile('icons/GT_logo.png', QtCore.QSize(32,32))
        self.setWindowIcon(app_icon)

        # Fixing an initialization problem (the dirty way)
        if self.checkedChs != []:
            idx = self.checkedChs[0]
            self.checkboxChs[idx].setChecked(False)
            self.checkboxChs[idx].setChecked(True)
        
    def change_timeoffset(self):
        self.timeoffset = self.timeoffsetSpinbox.value()
        self.update_plot()

    def _filterChannels(self, text):
        """ Shows only the channels whose name or number contains the search text """
        text = text.strip().lower()
        for idx in range(self.Nchannels):
            if self.chNames[idx] == "Inactive":
                continue
            match = text in self.chNames[idx].lower() or text in str(idx).zfill(3)
            self.checkboxChs[idx].setVisible(match)

    def isDigital(self, chnumber):
        """ Returns True if chnumber represents a digital channel. Edit this if more chnumbers need to be accounted for """
        if chnumber <= 31:
            return True
        elif (chnumber <= 107) & (chnumber >= 76):
            return True
        return False

    def start_SeqPlot(self):
        if self.startbutton.isChecked(): 
            self.startbutton.setText('Stop')
            self.pausestatus = False
        else:
            self.startbutton.setText('Start')
            self.pausestatus = True
            
    
    def _saveSettings(self):
        settings = {"checkedChs": self.checkedChs, "checkedDig": self.checkedDig, "timeoffset":self.timeoffset, "colortable": self.colortable}
        with open(self.config_filename, 'w') as f:
            json.dump(settings, f)
            logging.info("Config file saved !")
    
    def _loadSettings(self, defaultsettings=False):
        self.checkedChs = []
        self.checkedDig = []
        if defaultsettings:
            self.timeoffset = 0
            self.xlims_are_set = False
            return True
        try:
            with open(self.config_filename, 'r') as f:
                imported_settings = json.load(f)
                logging.info("Config file loaded !")
            self.timeoffset = imported_settings["timeoffset"]
            self.checkedChs = imported_settings["checkedChs"]
            self.checkedDig = imported_settings["checkedDig"]
            # self.colortable = imported_settings["colortable"]
        except:
            logging.info("No config file found.")
            self.timeoffset = 0
        

    def _formattext(self, label):
        """Formats a label by removing tabs, white spaces and ;"""
        return label.replace('\t', "").replace(";", "").replace(" ", "")

    def _formatlist(self, inputlist):
        """Returns a formatted array of channel names.
        Input:
        inputlist: ndarray from GoodTime commondef (raw)
        Output:
        res: ndarray of channel labels"""
        res = np.full(self.Nchannels,"Inactive", dtype=object)
        for label in inputlist:
            label = self._formattext(label)
            split = label.split("=")
            if len(split) > 1:
                try:
                    chname, chnumber = split[0], int(split[1])
                    res[chnumber] = chname
                except Exception as e:
                    logging.info(f"exception: {e}")
        return res

    def getlabels(self, commondef_fname):
        # listed_names = np.genfromtxt(commondef_fname, dtype='str', comments='//', delimiter = ' = ', skip_header=15, max_rows=self.Nchannels + 5, usecols=(0,))
        listed_names = np.genfromtxt(commondef_fname, dtype='str', comments='//', delimiter = '\n',
                                     skip_header=15, max_rows=self.Nchannels, usecols=(0,),
                                     encoding='latin1')
        return self._formatlist(listed_names)
    
    @QtCore.pyqtSlot(object)
    def update_data(self, data):
        self.datatemp = data
        if self.pausestatus == False and self.updateCheckbox.isChecked() or self.data == []:
            self.data_arrived = True
            self.data = data
            self.x = self.dtStep * np.arange(data[0].shape[0])
#            self.tracelabel.setText(str(len(self.data))+' traces in memory')
            self.update_plot()
        elif self.pausestatus == False and not self.updateCheckbox.isChecked():
            self.data_arrived = True
        else:
            pass

    def chselect(self, chn):
        '''
        Specific on SAROCEMA (on 26/03/2025).
        Returns data, formatted according to channel number specificity.
        channel number start with 0
        0  -- 31 digital channels NI6533 - Device 1
        32 -- 39 analog channels NI6733 16 bits - Device 2
            analog from -10 to +10 V
        40 -- 71 analog NI6723 13 bits - Device 3
            analog from -10 to +10 V
        72 -- 75 analog NI6259 16 bits - Device 5
            analog from -10 to +10 V
        76 -- 107 digital NI6259 - Device 5
        Device 4 (PIC6723, same as 3) not used 
        '''
        if chn >=0 and chn < 32: # Device 1 (digital)
            dataout = np.array(self.data[0][:,chn], dtype = np.float64)
        elif chn < 40:  # Device 2 - 16 bits
            # Conversion from digital value to V: 10 V <-> 32767 = 2**15 - 1
            dataout = np.array(self.data[1][:,chn-32], dtype = np.float64) / (2**15 - 1) * 10
        elif chn < 72:  # Device 3 - 13 bits analog from -10 to +10 V
            dataout = np.array(self.data[2][:,chn-40], dtype = np.float64) / (2**12 - 1) * 10
        elif chn < 76:  # Device 5 - 16 bits
            # Conversion from digital value to V: 10 V <-> 32767 = 2**15 - 1
            # Note: this channel is limited in range from data -4096 to +4095 due to improper GoodTime settings.
            # This results in a physical limitation over the possible values of output voltage.
            # This has nothing to do with the conversion performed here.
            dataout = np.array(self.data[3][:,chn-72], dtype = np.float64) / (2**15 - 1) * 10
        elif chn < 108: # Device 5 (digital)
            dataout = np.array(self.data[4][:,chn-76], dtype = np.float64)
        else:
            logging.error('channel number error!')
            return None
        return dataout
        
    ################################################################################
    ####                             PLOTTING                                   ####
    ################################################################################
    
    def _pen(self, channel):
        """ Builds a pyqtgraph pen for a given channel from self.colortable """
        r, g, b = self.colortable[channel]
        return pg.mkPen(color=(int(r*255), int(g*255), int(b*255)), width=self.linewidth)
    
    def _brush(self, channel, alpha=153): # alpha=153/255 = 0.6
        r, g, b = self.colortable[channel]
        return pg.mkBrush(int(r*255), int(g*255), int(b*255), alpha)

    def _tune(self, curve):
        """ Draw only what is actually visible, at screen resolution.
        Without this, every pan/zoom redraws all samples of every curve, most of which land
        off-screen or on top of each other. 'peak' keeps square edges and narrow pulses intact. """
        curve.setDownsampling(auto=True, method='peak')
        curve.setClipToView(True)
        return curve

    def _digital_fill(self, channel, x, y, baseline):
        """ Digital channel trace: one curve carrying its own shaded fill down to its baseline level.
        Using PlotDataItem's fillLevel replaces the old curve + invisible baseline + FillBetweenItem
        trio, i.e. one scene item per channel instead of three, and no polygon recomputed on redraw. """
        curve = self.ax2.plot(x, y, pen=self._pen(channel),
                              fillLevel=baseline, brush=self._brush(channel))
        return [self._tune(curve)]

    def _label(self, ax, channel, y0, anchor):
        """ Channel-name text item, in the channel's color. Y is anchored to the given data value;
        X is left to _updateLabelX, which keeps it pinned to the visible left edge of the plot. """
        r, g, b = self.colortable[channel]
        label = pg.TextItem(self.chNames[channel], color=(int(r*255), int(g*255), int(b*255)), anchor=anchor)
        label.setPos(ax.getViewBox().viewRange()[0][0], y0)
        ax.addItem(label, ignoreBounds=True) # excluded from autoRange, else the label (tracking the view) and
        return label                         # autoRange (tracking the label) feed back into an endless zoom-out

    def _updateLabelX(self):
        """ Keeps every channel label pinned to the current left edge of the (shared) x view, on pan/zoom/setXRange """
        x0 = self.ax1.getViewBox().viewRange()[0][0]
        for entry in self.dataplot:
            label = entry[-1] # last item in each dataplot entry is always the label
            label.setPos(x0, label.pos().y())

    def _updateDigitalYRange(self):
        """ Sets ax2's y range from the known digital offsets, replacing autorange (which would
        rescan every item's data bounds on each setData call). """
        bottom = -1.1*max(len(self.checkedDig) - 1, 0) - 0.2
        self.ax2.setYRange(bottom, 1.2, padding=0)

    def _updateRowStretch(self):
        """ Gives the digital plot vertical space proportional to how many digital channels are shown,
        instead of a fixed 50/50 split that wastes space when only 1-2 channels are selected. """
        self.canvas.ci.layout.setRowStretchFactor(0, 3) # analog: fixed baseline share
        self.canvas.ci.layout.setRowStretchFactor(1, max(len(self.checkedDig), 1))

    def init_plot(self, num):
        i = num
        if self.isDigital(i):
            newplot = self._digital_fill(i, [0], [0], 0.0)
            newplot.append(self._label(self.ax2, i, 0.5, anchor=(0, 0.5))) # mid-height between 0 (baseline) and 1 (high)
        else:
            curve = self._tune(self.ax1.plot([0], [0], pen=self._pen(i)))
            label = self._label(self.ax1, i, 0, anchor=(0, 0)) # anchor's bottom-left sits at the point -> text renders above it
            newplot = [curve, label]
        self.dataplot.append(newplot)
        if i in self.checkedChs:
            self.checkboxChs[i].setStyleSheet('background-color: rgba('+ self.colortable_pyqt[i]  + ', 255 ); \
                                              font-weight:bold;color:black;')
        else:
            self.checkboxChs[i].setStyleSheet('background-color: rgba('+ self.colortable_pyqt[i] + ', 32 ); \
                                              font-weight:normal; color:white;')

        return True

    def add_plot(self):
        boxtext = self.sender()
        i = int(boxtext.text()[2:5])
        if self.checkboxChs[i].isChecked():
            self.checkedChs.append(i)
            x = self.x - self.timeoffset
            if i in self.listDig:
                self.checkedDig.append(i)
                offset = -1.1*float(self.checkedDig.index(i)) # shift digital lines according to the position in the list
                y = self.chselect(i) + offset
                newplot = self._digital_fill(i, x, y, offset)
                newplot.append(self._label(self.ax2, i, offset + 0.5, anchor=(0, 0.5)))
            else:
                y = self.chselect(i)
                curve = self._tune(self.ax1.plot(x, y, pen=self._pen(i)))
                label = self._label(self.ax1, i, y[0], anchor=(0, 1))
                newplot = [curve, label]
            self.checkboxChs[i].setStyleSheet('background-color:rgba('+  self.colortable_pyqt[i]  + ', 255 ) ;\
                                              font-weight:bold; color:black;')
            self.dataplot.append(newplot)
            
            if not self.xlims_are_set:
                self.ax1.setXRange(np.min(x), np.max(x))
                self.ax2.setXRange(np.min(x), np.max(x))
                self.xlims_are_set = True
        else:
            self.checkboxChs[i].setStyleSheet('background-color:rgba('+  self.colortable_pyqt[i]  + ', 32) ;\
                                              font-weight:normal;color:white;')
            if i in self.checkedChs:
                idx2remove = self.checkedChs.index(i)
                target_ax = self.ax2 if self.isDigital(i) else self.ax1
                for item in self.dataplot[idx2remove]: # curve (+ baseline/fill for digital channels)
                    target_ax.removeItem(item)
                del self.dataplot[idx2remove]
                self.checkedChs.remove(i)
            if i in self.checkedDig:
            # if i in self.listDig:
                old_checkedDig = self.checkedDig.copy() # save old list to know how much they were shifted
                self.checkedDig.remove(i)               # new list to determine how much they should be shifted
                for j, jj in enumerate(self.checkedChs): # to reposition the digital lines
                    if jj in self.checkedDig:
                        delta = 1.1*float(old_checkedDig.index(jj) - self.checkedDig.index(jj))
                        curve, label = self.dataplot[j][0], self.dataplot[j][1]
                        newoffset = -1.1*float(self.checkedDig.index(jj))
                        curve.setData(curve.xData, curve.yData + delta,
                                      fillLevel=newoffset)             # shift the line and its fill baseline...
                        label.setPos(label.pos().x(), label.pos().y() + delta) # ...and its label together

        self._updateRowStretch()
        self._updateDigitalYRange()

    def update_plot(self):
        """
        Updates plot with new data.
        """
        for i in range(len(self.dataplot)):
            idx = self.checkedChs[i]
            x = self.x - self.timeoffset
            if self.isDigital(idx):
                offset = -1.1*float(self.checkedDig.index(idx))
                self.dataplot[i][0].setData(x, self.chselect(idx) + offset, fillLevel=offset)
            else:
                y = self.chselect(idx)
                self.dataplot[i][0].setData(x, y)
                label = self.dataplot[i][1]
                label.setPos(label.pos().x(), y[0]) # keep current x (tracked by _updateLabelX), refresh y to new data

    def clear_plot(self):
        for i in range(len(self.dataplot)):
            idx = self.checkedChs[i]
            target_ax = self.ax2 if self.isDigital(idx) else self.ax1
            for item in self.dataplot[i]: # curve + label
                target_ax.removeItem(item)
            self.checkboxChs[idx].setChecked(False)
            self.checkboxChs[idx].setStyleSheet('background-color:rgba('+  self.colortable_pyqt[idx]  + ', 32); \
                                              font-weight:normal; color:white;') # was indexed by position, not channel
        self.dataplot = []
        self.checkedChs = []
        self.checkedDig = []
        self._updateRowStretch()
        self._updateDigitalYRange()
        self.ax1.setXRange(self.x[0] - self.timeoffset, self.x[-1] - self.timeoffset)

    def reset_zoom(self):
        self.ax1.setXRange(self.x[0] - self.timeoffset, self.x[-1] - self.timeoffset)
    
    def reset_data(self):
#        self.data, self.x, self.datatemp = [],[],[]
#        self.clear_plot()
#        self.tracelabel.setText('x traces in memory')
        if self.data_arrived:
            self.data = self.datatemp
            self.x = self.dtStep *np.arange(self.data[0].shape[0])
            
            self.data_arrived = False
        self.update_plot()
    
    def _toggle_cursors(self):
        if self.togglecursorscheckbox.isChecked():
            self.ax1.addItem(self.cursors_ax1)
            self.ax2.addItem(self.cursors_ax2)
            self._update_delta_t()
        else:
            self.ax1.removeItem(self.cursors_ax1)
            self.ax2.removeItem(self.cursors_ax2)
            self.cursorlabel.setText('')
            
    def _move_cursor2(self):
        self.cursors_ax2.setRegion(self.cursors_ax1.getRegion())
        self._update_delta_t()
        
    def _move_cursor1(self):
        self.cursors_ax1.setRegion(self.cursors_ax2.getRegion())
        self._update_delta_t()
        
    def _update_delta_t(self):
        deltat = np.diff(self.cursors_ax1.getRegion())[0]
        text = f"\u0394t = {deltat:.2f} ms"
        self.cursorlabel.setText(text)
    
#    def save(self):
#        if self.data != []:
#            data2save = []
#            for i in range(len(self.data)):
#                if self.datacam[i] is not None:
#                    data2save.append(self.datacam[i].tolist() + self.data[i].tolist())
#                else:
#                    data2save.append(self.data[i].tolist())
#            fileToSave,_ = QtW.QFileDialog.getSaveFileName(self, 
#                        'Save counter data', 'C:\\', 'csv file (*.csv);;All files(*.*)')
#            with open(fileToSave, 'w', newline='') as file:
#                w = csv.writer(file, delimiter=',')
#                for roww in data2save:
#                    w.writerow(roww)
#        

    def closeEvent(self, event):
    # If window is closed
#        self.hide()
        self.goodTime_thread.quit(); self.goodTime_thread.wait()
        self._saveSettings()
#        np.seterr(**self.oldsett)  # reset numpy to default settings
        event.accept()

class GoodTimeControl(QtCore.QObject):
    goodTimeData = QtCore.pyqtSignal(object)
    
    def __init__(self, fileName):
        super().__init__()
        self.fileName = fileName
        self.lastmodtime = path.getmtime(self.fileName)
        self.active = True
        self.timer = QtCore.QTimer(self, interval=100)
        self.timer.timeout.connect(self.acquire)
        self.startcount = 0
        
    @QtCore.pyqtSlot()
    def start(self):
        self.timer.start()
        
    @QtCore.pyqtSlot(bool)
    def setSeqPlotState(self, state):
        self.active = state
        
    @QtCore.pyqtSlot()
    def acquire(self):
        """ this is the method running indefinitly in the associated thread """
        if self.active:
            self.get_data()
    
    def get_data(self):
        self.lastmodtimeNOW = path.getmtime(self.fileName + '/AnaBuffer1.bin')
        if self.startcount == 0:
            self.dataRetriever()
        if abs(self.lastmodtimeNOW - self.lastmodtime) >= 0.2:
            logging.debug("Retrieving data")
            self.dataRetriever()
            
    def dataRetriever(self):
        Device2 = np.fromfile(self.fileName + '/AnaBuffer1.bin', dtype=np.int16).reshape(-1,8)
        Device3 = np.fromfile(self.fileName + '/AnaBuffer2.bin', dtype=np.int16).reshape(-1,32)
        Device5ana = np.fromfile(self.fileName + '/AnaBuffer3.bin', dtype=np.int16).reshape(-1,4)
        Device1 = np.fromfile(self.fileName + '/DigBuffer1.bin', dtype=np.uint8).reshape(-1,1)
        Device1 = np.flip(np.unpackbits(Device1, axis=1), axis=1).reshape(-1,32)
        Device5dig = np.fromfile(self.fileName + '/DigBuffer2.bin', dtype=np.uint8).reshape(-1,1)
        Device5dig = np.flip(np.unpackbits(Device5dig, axis=1), axis=1).reshape(-1,32)
        dataout = [Device1, Device2, Device3, Device5ana, Device5dig]
        
        self.lastmodtime = self.lastmodtimeNOW
        self.goodTimeData.emit(dataout)
        self.startcount += 1
        time = datetime.now().strftime("%H:%M:%S")
        logging.info("@ " + time + f': Loading dataset #{self.startcount}')
            

class GoodTimeControlDummy(QtCore.QObject):
    goodTimeData = QtCore.pyqtSignal(object)
    
    def __init__(self, fileName):
        super().__init__()
        self.fileName = fileName
        self.lastmodtime = path.getmtime(self.fileName)
        self.active = False
        self.timer = QtCore.QTimer(self, )
        # self.timer.timeout.connect(self.acquire)
        self.startcount = 0
        self.dataRetriever()
        
    @QtCore.pyqtSlot()
    def start(self):
        pass
        # self.timer.start()
        
    @QtCore.pyqtSlot(bool)
    def setSeqPlotState(self, state):
        self.active = state
        
    @QtCore.pyqtSlot()
    def acquire(self):
        """ this is the method running indefinitly in the associated thread """
        if self.active:
            self.get_data()
    
    def get_data(self):
        self.lastmodtimeNOW = path.getmtime(self.fileName + '/AnaBuffer1.bin')
        if self.startcount == 0:
            self.dataRetriever()
        if abs(self.lastmodtimeNOW - self.lastmodtime) >= 0.2:
            self.dataRetriever()
            
    def dataRetriever(self):
        Device2 = np.fromfile(self.fileName + '/AnaBuffer1.bin', dtype=np.int16).reshape(-1,8)
        Device3 = np.fromfile(self.fileName + '/AnaBuffer2.bin', dtype=np.int16).reshape(-1,32)
        Device5ana = np.fromfile(self.fileName + '/AnaBuffer3.bin', dtype=np.int16).reshape(-1,4)
        Device1 = np.fromfile(self.fileName + '/DigBuffer1.bin', dtype=np.uint8).reshape(-1,1)
        Device1 = np.flip(np.unpackbits(Device1, axis=1), axis=1).reshape(-1,32)
        Device5dig = np.fromfile(self.fileName + '/DigBuffer2.bin', dtype=np.uint8).reshape(-1,1)
        Device5dig = np.flip(np.unpackbits(Device5dig, axis=1), axis=1).reshape(-1,32)
        dataout = [Device1, Device2, Device3, Device5ana, Device5dig]
        
        self.lastmodtime = self.lastmodtimeNOW
        self.goodTimeData.emit(dataout)
        self.startcount += 1
        time = datetime.now().strftime("%H:%M:%S")
        logging.info("@ " + time + f': Loading dataset #{self.startcount}')
            
                        

if __name__ == '__main__':
    logging.basicConfig(level=logging.DEBUG)
    app = QtCore.QCoreApplication.instance() # checks if QApplication already exists 
    if app is None: # create QApplication if it doesnt exist 
        app = QtW.QApplication(sys.argv)
    goodtimefolder = "//MOUFFETARD/goodTime_exchange"
    commondefpath = goodtimefolder + '/SAROC_Commondefs_2026_11_17.sqi'
    # goodtimefolder = "_sampleGTfiles"
    # commondefpath = "_sampleGTfiles/SAROC_Commondefs_2026_07_24.sqi"
    goodTimeSeq = GoodTimeWindow(goodtimefolder, commondef=commondefpath,
                                 simulate=False)
    goodTimeSeq.activateWindow()
    app.aboutToQuit.connect(app.deleteLater)
    qdarktheme.setup_theme()
    app.exec_()
    # pyqtgraph's per-plot context menu (QMenu containing a QWidgetAction) segfaults when
    # PyQt5/sip destroys it during normal interpreter shutdown. Skip Python's teardown entirely;
    # all app-level cleanup (thread stop, settings save) already happened in closeEvent().
    os._exit(0)