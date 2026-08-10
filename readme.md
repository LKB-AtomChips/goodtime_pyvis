# GoodTime Python Visualisation

## Changelog
- v0 (before 2020): existing script from tmazzoni at SYRTE
- v1 (Nov 2024): adapted by Clément for SAROCEMA
- v2 (Aug 2026): changed backend & added features for searching channels & measuring intervals

## How to use
### Manual execution
Run `goodTime_pyvis.py` in a virtual environment described by `requirements.txt`.

On the Detection PC, this can be done with the 2 commands:
`D:\PythonProjects\_venvs\goodtimevis\Scripts\activate.bat
python D:\PythonProjects\goodTime_pyvis\goodTime_pyvis.py`
(On Sarocema Detection computer, this virtual environment is called "goodtimevis", and is located in
`D:\PythonProjects\_venvs`.)

### BATCH script
On the Detection PC, double-click `laucnhgoodTime_pyvis.bat`.

## Principle
Each time a GoodTime sequence is executed, it will write analog & digital values to a set of buffers that are passed on to the NI cards.
Additionally, those buffers are written in the "goodTime_exchange" folder (on GoodTime PC: `C:\homes\goodTime_exchange`). This folder is accessible over a local network with the Detection computer.
This script then translates this data into user-readable values. It also includes a thread that updates data in real time whenever an update is detected.

Warning: In order for this to work, the "**commondef**" (file that contains correspondence between channel numbers and their name in goodtime) has to correspond to the one of the experiment. Please keep this in mind whenever changing channel numbering or naming in the commondef. You can edit commondef path directly in the `GoodTime_pyvis.py`.
