adb wait-for-device root
adb remount
 
adb shell "echo 1958400 > /sys/devices/system/cpu/cpu0/cpufreq/scaling_min_freq"
adb shell "echo 1958400 > /sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq"
 
adb shell "echo 1958400 > /sys/devices/system/cpu/cpu1/cpufreq/scaling_min_freq"
adb shell "echo 1958400 > /sys/devices/system/cpu/cpu1/cpufreq/scaling_max_freq"
 
adb shell "echo 1958400 > /sys/devices/system/cpu/cpu2/cpufreq/scaling_min_freq"
adb shell "echo 1958400 > /sys/devices/system/cpu/cpu2/cpufreq/scaling_max_freq"
 
adb shell "echo 1958400 > /sys/devices/system/cpu/cpu3/cpufreq/scaling_min_freq"
adb shell "echo 1958400 > /sys/devices/system/cpu/cpu3/cpufreq/scaling_max_freq"
 
adb shell "echo 2400000 > /sys/devices/system/cpu/cpu4/cpufreq/scaling_max_freq"
adb shell "echo 2400000 > /sys/devices/system/cpu/cpu4/cpufreq/scaling_min_freq"
 
adb shell "echo 2400000 > /sys/devices/system/cpu/cpu5/cpufreq/scaling_max_freq"
adb shell "echo 2400000 > /sys/devices/system/cpu/cpu5/cpufreq/scaling_min_freq"
 
adb shell "echo 2400000 > /sys/devices/system/cpu/cpu6/cpufreq/scaling_max_freq"
adb shell "echo 2400000 > /sys/devices/system/cpu/cpu6/cpufreq/scaling_min_freq"

adb shell "echo 2400000 > /sys/devices/system/cpu/cpu7/cpufreq/scaling_max_freq"
adb shell "echo 2400000 > /sys/devices/system/cpu/cpu7/cpufreq/scaling_min_freq"

adb shell "echo performance > /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"
adb shell "echo performance > /sys/devices/system/cpu/cpu4/cpufreq/scaling_governor"
adb shell "echo performance > /sys/devices/system/cpu/cpu7/cpufreq/scaling_governor"


#----------
adb shell "cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_min_freq"
adb shell "cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq"
 
adb shell "cat /sys/devices/system/cpu/cpu1/cpufreq/scaling_min_freq"
adb shell "cat /sys/devices/system/cpu/cpu1/cpufreq/scaling_max_freq"
 
adb shell "cat /sys/devices/system/cpu/cpu2/cpufreq/scaling_min_freq"
adb shell "cat /sys/devices/system/cpu/cpu2/cpufreq/scaling_max_freq"
 
adb shell "cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_min_freq"
adb shell "cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_max_freq"
 
adb shell "cat /sys/devices/system/cpu/cpu4/cpufreq/scaling_max_freq"
adb shell "cat /sys/devices/system/cpu/cpu4/cpufreq/scaling_min_freq"
 
adb shell "cat /sys/devices/system/cpu/cpu5/cpufreq/scaling_max_freq"
adb shell "cat /sys/devices/system/cpu/cpu5/cpufreq/scaling_min_freq"
 
adb shell "cat /sys/devices/system/cpu/cpu6/cpufreq/scaling_max_freq"
adb shell "cat /sys/devices/system/cpu/cpu6/cpufreq/scaling_min_freq"

adb shell "cat /sys/devices/system/cpu/cpu7/cpufreq/scaling_max_freq"
adb shell "cat /sys/devices/system/cpu/cpu7/cpufreq/scaling_min_freq"


adb shell "cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"
adb shell "cat /sys/devices/system/cpu/cpu4/cpufreq/scaling_governor"
adb shell "cat /sys/devices/system/cpu/cpu7/cpufreq/scaling_governor"






