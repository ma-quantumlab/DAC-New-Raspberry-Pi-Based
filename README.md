# DAC-New-Raspberry-Pi-Based
DAC (New) based on Raspberry Pi, shares very similar hardware architecture with **DAC-New-Arduino-U4-Based** DAC Box. The advantage of this version is that it allows you to install both AD5791 and AD5780 so that you can mix and combine them in any number or order, depending on your needs. This is done by changing the **device tree config file**, which is explained in the software install guide of the system.

Note: For proper setup, you only need **AD57xx-Install-Script.sh** and **dacctl.py** in software; the rest of the parts in the repo are tutorials. If your TF card space is limited, you can only download these two files.

Note:
There are three different generations of DAC Box.
- DAC(Old): The first version, designed by Yisheng & Yupeng, archived version.
- DAC(New): The second version, similar to DAC(Old), using UNO R4 and rewrites the software. 
- DAC(Linux): The third version, using Raspberry Pi and supports AD5791 & AD5780.  **This is the current repo version**

