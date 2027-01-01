# Out-of-tree build for the vendored AD5791/AD5780 IIO DAC driver.
# KERNELRELEASE is supplied by kbuild/DKMS; when building by hand it defaults
# to the running kernel so the module matches the kernel it will be loaded into.
obj-m += ad5791.o

KERNELRELEASE ?= $(shell uname -r)
KDIR ?= /lib/modules/$(KERNELRELEASE)/build

all:
	$(MAKE) -C $(KDIR) M=$(CURDIR) modules

clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean

.PHONY: all clean
