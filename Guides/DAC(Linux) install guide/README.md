# DAC (Linux) Quick Install Guide

## Hardware Setup

0. Prepare a TF card with the following specs:
    - capacity greater than 16GB, supports UHS-3 Speed (**Must**)
    - Higher specs in capacity and speed are preferable, affecting the refresh rate of the DAC (**Preferable**)

## Software Setup

## Step 1. 
Download the Raspberry Pi Imager from the official website and install. (https://www.raspberrypi.com/software/)
![image.png](c1df390c-9524-49b2-b1d6-b2bf8c7262b1.png)

Choose a proper device you would like to deploy. The following demo uses a Raspberry Pi 5 and AD5791 as an example.\
![image.png](c514f27b-b15e-407b-b6d2-2969e9b3f045.png)

Then, install your OS.\
![image.png](a7e12eef-5df0-41d8-b1cc-f207db77ea7d.png)\
Note:
- You need to choose Raspberry Pi OS **Lite** and the correct version (either **32-bit or 64-bit**), depending on your RPI hardware. Choose the **64-bit** OS if the hardware supports it; if not, choose the 32-bit OS as a fallback.
- The code runs on Raspberry Pi OS, but other Debian-based distributions should also work.
\
![image.png](b3a661bb-7b94-461a-aa79-0d5323f3e809.png)

Hit next and you will be asked to customize the settings, hit **YES** and **Edit Settings**, set the following parameters:
- Username: **ad5791**
- Password: **ad5791**
- Set your timezone accordingly.
\
![image.png](84514670-40a5-44af-bcd6-2a865653e495.png)

Then go to Services, **Enable SSH - Use password authentication**\
![image.png](17875a69-0177-4edd-a8f9-fce8f562c1c7.png)

Hit **YES** after you have finished all settings, and hit **YES** again to apply.\
![image.png](d823458b-0afa-4aa7-8584-ffcbf851ac46.png)

Confirm that there is no valuable data before you erase your SD card.\
![image.png](0dc06269-7a05-409f-9301-713a94f72b8c.png)

Wait until it writes all useful data into your TF card, remove the card, and plug it back into the Raspberry Pi once it is done.


```python

```

## Step 2.
Remove your SD card and place it into the Raspberry Pi TF slot. It's time to power up.
![IMG_9051.jpg](fd00c47e-1e36-41ce-bad4-1042400793e5.jpg)\
Note: The first initial bootup is normally longer than later-on power cycles, but a rough estimate of 5 minutes is normally enough.

We can confirm the success power on by going to the router's admin website. If we can obtain a valid IP address for our Raspberry Pi, it is ready for the next step. Otherwise, please check your router config and software config.\
![image.png](c1e4546f-761e-4260-8022-2ecd2cbddd10.png)

Connect the SSH shell via Putty or Windows terminal. The username and account are the same, both **ad5791**.\
![Screenshot 2025-06-26 162728.png](7df98a3a-3d90-4683-be73-c40da5f9688f.png)

Type in the command:
``` bash
sudo raspi-config
```
Navigate to **Interface Options - SPI**, press Enter to enable SPI Interface, hit YES and using TAB to switch to Finish to exit the tool.
![Screenshot 2025-06-26 163116.png](dc96e109-4a6b-40a4-8f0d-84b6914a870d.png)\
![Screenshot 2025-06-26 163152.png](582cbb2d-8168-401a-bef9-7d4137df2a0b.png)

After you exit the *raspi-config* tool, type in the command:
```bash
sudo reboot
```
Wait for a couple of minutes and reconnect to the terminal.\
![Screenshot 2025-06-26 164108.png](46cb6d05-ca81-4646-b4a8-ac8d08af0dbb.png)

Type in the command:
```bash
ls /dev/spi*
```
You should see **one or multiple** SPI devices depending on your system.\
![image.png](f21c9210-a33c-4d90-8c78-3b84f69bc80e.png)

In the demo picture above, we are interested in */dev/spidev0.0* and */dev/spidev0.0*. Different names should appear on different hardware variants; however, if none exist, please check your previous steps.

**WARNING: FOR RASPBERRY PI 5, */dev/spidev10.0* IS ALWAYS EXISTING AND IT IS USED FOR SOUTHBRIDGE COMMUNICATION. DO NOT MESS WITH THIS PORT.**

## Step 3.
**THIS STEP ASSUMES YOUR HARDWARE CONNECTION IS COMPLETE! OTHERWISE, THE FOLLOWING STEP MAY FAIL.**
Depending on your GitHub Access, you may want to pick either one of the following methods.
- **Step 3A**: You don't have GitHub Repo access, we will using DropBox.
- **Step 3B**: You do have GitHub Repo access, so we can directly clone the files.


### Step 3A:
Once you have confirmed that you have enabled SPI devices and the system shows the SPI device correctly in the previous step, type in the command:
```bash
sudo poweroff
```
To confirm the shutdown of the system, you can wait for around 1 minute. This is also observable on the Raspberry Pi that the LED turns red or off, depending on your model. After you have confirmed it is properly shut down, remove the TF card from the back and plug it back into the computer.

Go to *\Dropbox\Hardware designs\AD57xx Raspberry Pi\Software* folder, you will download **AD57xx-Install-Script.sh** and **dacctl.py** to your TF card root folder (/bootfs).\
![image.png](385c9432-dc17-428d-bee9-bce86d27d0ee.png)

After you have done this, remove the TF card and plug it back into the Raspberry Pi, power up the RPI by reconnecting it's power cord (or re-power the entire system). Once you reconnected to your RPI, type in the following command:
```bash
sudo mv /boot/firmware/AD57xx-Install-Script.sh ~
sudo mv /boot/firmware/dacctl.py ~
```
![image.png](0c2af086-7210-478f-b1dd-296407529420.png)\
This step is to copy the files to the user's folder.

### Step 3B:
Since you have the GitHub repo access, first make sure you have git installed on your Raspberry Pi with the command:
```bash
sudo apt update && sudo apt install git -y
```
Then, apply this command:
```bash
cd ~ && git clone https://github.com/ma-quantumlab/DAC-New-Raspberry-Pi-Based.git
cp ./DAC-New-Raspberry-Pi-Based/AD57xx-Install-Script.sh ~
cp ./DAC-New-Raspberry-Pi-Based/dacctl.py ~
```

Note: You will need a valid token (key) to download this repo, which requires you to have a valid GitHub account, and also have the account access to the current repo. Details may be found here. (https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)

## Step 4.
Use the following command to make sure you have the correct file in the correct location, and assign permissions to execute.
```bash
ls
sudo chmod +x AD57xx-Install-Script.sh && sudo chmod +x dacctl.py
```
![Screenshot 2025-06-26 170216.png](83d28763-8aed-467c-90db-fd5dc51541b2.png)

After that, type in the following command:
```bash
sudo bash AD57xx-Install-Script.sh
```
![Screenshot 2025-06-26 170348.png](430b3c37-99ed-4017-af73-77e75a8c0392.png)\
The script should automatically start the deployment.

Wait for a while, and you will be prompted to edit the actual config file used in DAC setup. This file, aka *rpi-ad5791-overlay.dts*, is the device-tree file used to tell the kernel how the DAC is set up. The overall file can be viewed here.
(https://raw.githubusercontent.com/analogdevicesinc/linux/refs/heads/rpi-5.4.y/arch/arm/boot/dts/overlays/rpi-ad5791-overlay.dts)

In this demo, we are using a Raspberry Pi 5 and an AD5791 setup, so we edit the file like this:
- 1. Add compatibility support for Raspberry Pi 5. (Note: The file already contains support for Raspberry Pi 3B+, 4, Zero W, Zero 2W)\
![Screenshot 2025-06-26 175356.png](42304628-fe13-4d34-8f9e-ecd3bc2cf61b.png)
- 2. Change both *vdd*, *vcc* range to $+-10V$, which is the DAC max and min output.\
![Screenshot 2025-06-26 175439.png](5ea3e286-16bc-45ad-b6ad-7a96da6e431c.png)
- 3. **IMPORTANT** Change the configs according to your needs; this is an essential step to make sure you created a readable table for the device to comprehend. The following picture creates 4 channels in total, with 2 * AD5780 and 2 * AD5791.\
![Screenshot 2025-07-17 183831.png](0873f8ea-1f79-4b2e-8728-352153f0795d.png)
    - **This code defines the SYNC pin needed for SPI communications.**
        ```bash
        cs-gpios = <&gpio 8 0>, <&gpio 7 0>, <&gpio 23 0>, <&gpio 24 0>;
        ```
    - **This code matches the ```cs-gpios``` above to corresponding registers, similar to ```Arrays[]``` in C.**
        ```bash
        reg = <X>;
        ```
        This means ```reg = <0> == <&gpio 8 0>, reg = <1> == <&gpio 7 0>```, etc;
    - **This code defines the device label needed for the *dacctl* program to match the channels and model info.**
        ```bash
        label = "ad57XX_N";
        ```
        It must match ```N = device_channel, ad57XX = device_model```
    - **This code defines the SPI bus CLK frequency, max is 125MHz.**
        ```bash
        spi-max-frequency = <10000000>;
        ```
        The CLK frequency is higher the better, as long as it does not affect the signal integrity.

    - There is a demo file for the ```.dts``` file on the GitHub page for reference. (and in the folder, if you proceed from Step 3B, it is automatically downloaded into the repo folder.)

After these modifications, save the file editor and exit, and the script will continue its work. Once it is done, perform a *reboot* as requested by the script.\
![image.png](75caa6db-351b-4ffb-9333-35bb5dd715ee.png)

## Step 5.

Once you have rebooted, log back in and execute this command:
```bash
ls /sys/bus/iio/devices/
```
If everything works right, you should see one or multiple **iio:deviceX** in this folder.\
![Screenshot 2025-07-17 184004.png](fbdf16be-16c8-4514-84d4-2f34d605918e.png)\
**NOTE: iio:deviceX is not the ID you defined in the device_tree_file.dts above, it is the kernel label. The actual name user defined is inside of ```\iio:deviceX\label```, shown in the following picture.**\
![Screenshot 2025-07-17 184225.png](49f34d8f-bd16-497b-9123-755049b263bb.png)

Now, we can use the command to test our DAC setup. Type in the following command to access help about the program.
```bash
sudo ./dacctl.py -h
```

Now the DAC server has been properly set up.

## Step 6. (Optional guide about the program dacctl)
Upon you type in -h command in the terminal, you retrieve the help info about the program. Program **MUST** run as sudo to operate on DAC IO devices.

```bash
ad5791@raspberrypi:~ $ sudo ./dacctl.py -h
usage: dacctl [-h] -c CHANNEL [-v] {set,read,power,mode,reset,ramp} ...

Control AD5780/AD5791 DAC via IIO sysfs

positional arguments:
  {set,read,power,mode,reset,ramp}
    set                 Set the output voltage
    read                Read back current voltage
    power               Get or set powerdown status
    mode                Get or set powerdown mode
    reset               Reset DAC via power cycle
    ramp                Ramp voltage to target at specified speed (V/s)

options:
  -h, --help            show this help message and exit
  -c CHANNEL, --channel CHANNEL
                        DAC index (the number after "_" in the label, e.g. 0 for ad5791_0)
  -v, --verbose         Verbose output
```

The command is separated into two parts below:
```bash
-c \ #OR --channel, hardware DAC channel connected to the Raspberry Pi. It automatically detects what device you are using.

{commands} \ # functionality
{parameters} # arguments used by the function
```
While the ```-c N``` command automatically searches the ```iio:deviceX``` for label that matches ```label = ad57xx_N```.
