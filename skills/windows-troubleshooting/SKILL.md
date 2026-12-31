---
name: windows-troubleshooting
version: 1.0.0
description: Windows Server troubleshooting for SAP, HANA, and application workloads
trigger:
  - category: "windows"
  - tags: ["windows", "windows server", "os", "server", "ad"]
  - condition: "system == 'Windows'"
priority: 30
tools:
  - search_kb
  - search_similar_tickets
  - get_ticket
required_permissions:
  - read
---

# Windows Server Troubleshooting Skill

## Purpose
Provide systematic troubleshooting for Windows Server issues affecting SAP, HANA, and application workloads.

## Scope
Covers Windows Server 2016, 2019, 2022 (LTSC) and SAC releases.

## Common Issue Categories

### 1. System Performance
- **CPU**: High usage, processor queues, NUMA misconfiguration
- **Memory**: Working set, committed bytes, page file, large pages
- **Disk I/O**: Latency, throughput, Storage Spaces, CSV
- **Network**: RSS, VMQ, NIC teaming, SDN

### 2. Service & Process Issues
- **Windows Services**: SAPHostAgent, SAP Service, HANA, SQL Server
- **SAP Instances**: sapstartsrv, dispatcher, work processes
- **IIS/ASP.NET**: App pools, worker processes, .NET CLR
- **Scheduled Tasks**: Backup, maintenance, SAP jobs

### 3. Storage & Filesystem
- **NTFS/ReFS**: Space, fragmentation, compression, deduplication
- **Cluster Shared Volumes (CSV)**: Redirect I/O, ownership
- **Storage Spaces Direct (S2D)**: Resiliency, repair, performance
- **NFS/SMB Shares**: Permissions, locking, oplocks

### 4. Network & Connectivity
- **TCP/IP**: Port exhaustion, TIME_WAIT, chimney offload
- **Firewall**: Windows Defender, domain/private/public profiles
- **DNS/DHCP**: Resolution, scavenging, DHCP failover
- **WinRM/PSRemoting**: Trusted hosts, authentication

### 5. Active Directory & Identity
- **Domain Controllers**: Replication, SYSVOL, FSMO
- **Group Policy**: SAP settings, security, software restriction
- **Kerberos/NTLM**: SPNs, delegation, constrained delegation
- **Certificates**: Auto-enrollment, renewal, KMS

### 6. Hyper-V & Virtualization
- **VM Integration Services**: Version, heartbeat, backup
- **Dynamic Memory**: Startup, minimum, maximum, buffer
- **Live Migration**: Networks, performance, downtime
- **Checkpoints**: Production vs standard, performance impact

## Diagnostic Procedures

### 1. System Health Overview
```powershell
# Quick health
Get-ComputerInfo | Select WindowsProductName, WindowsVersion, TotalPhysicalMemory, CsProcessors
Get-CimInstance Win32_OperatingSystem | Select FreePhysicalMemory, TotalVisibleMemorySize
Get-CimInstance Win32_LogicalDisk | Select DeviceID, @{N="FreeGB";E={[math]::Round($_.FreeSpace/1GB,2)}}, @{N="SizeGB";E={[math]::Round($_.Size/1GB,2)}}

# Performance counters (real-time)
Get-Counter "\Processor(_Total)\% Processor Time", "\Memory\Available MBytes", "\PhysicalDisk(_Total)\Avg. Disk sec/Read", "\PhysicalDisk(_Total)\Avg. Disk sec/Write" -SampleInterval 2 -MaxSamples 5
```

### 2. Process & Service Analysis
```powershell
# SAP processes
Get-Process -Name "*sap*", "*hana*", "*sql*" | Select Name, Id, CPU, WS, VM

# Services
Get-Service -Name "*SAP*", "*HANA*", "*SQL*" | Where Status -ne 'Running'
Get-Service -Name "SAPHostAgent", "SAP<SID>_<Instance>" | Select Name, Status, StartType

# Event logs for SAP
Get-WinEvent -LogName Application -FilterXPath "*[System[Provider[@Name='SAP*']]]" -MaxEvents 50
Get-WinEvent -LogName System -FilterXPath "*[System[Level=2]]" -MaxEvents 20
```

### 3. Memory & Page File
```powershell
# Memory details
Get-CimInstance Win32_OperatingSystem | Select TotalVisibleMemorySize, FreePhysicalMemory, TotalVirtualMemorySize, FreeVirtualMemory, SizeStoredInPagingFiles, FreeSpaceInPagingFiles

# Large pages (for HANA/SQL)
Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management" -Name LargePagesPerPage

# Page file config
Get-CimInstance Win32_PageFileSetting | Select Name, CurrentUsage, PeakUsage, AllocatedBaseSize
```

### 4. Disk & Storage
```powershell
# Disk space
Get-Volume | Select DriveLetter, FileSystemLabel, @{N="SizeGB";E={[math]::Round($_.Size/1GB,2)}}, @{N="FreeGB";E={[math]::Round($_.SizeRemaining/1GB,2)}}

# Disk performance
Get-Counter "\PhysicalDisk(*)\Avg. Disk sec/Read", "\PhysicalDisk(*)\Avg. Disk sec/Write", "\PhysicalDisk(*)\Current Disk Queue Length" -SampleInterval 2 -MaxSamples 5

# Storage Spaces / S2D
Get-StoragePool | Where IsPrimordial -eq $false | Get-PhysicalDisk | Select FriendlyName, MediaType, HealthStatus, OperationalStatus, Size
Get-StoragePool | Where IsPrimordial -eq $false | Get-VirtualDisk | Select FriendlyName, ResiliencySettingName, HealthStatus, OperationalStatus, SizeRemaining
```

### 5. Network
```powershell
# Network adapters & RSS
Get-NetAdapter | Select Name, InterfaceDescription, Status, LinkSpeed, MacAddress
Get-NetAdapterRss | Select Name, Enabled, NumberOfReceiveQueues

# Firewall
Get-NetFirewallProfile | Select Name, Enabled, DefaultInboundAction, DefaultOutboundAction
Get-NetFirewallRule -DisplayName "*SAP*" -Enabled True | Select DisplayName, Enabled, Action, Direction, LocalPort

# Ports
Get-NetTCPConnection -State Listen | Select LocalAddress, LocalPort, OwningProcess, State
Test-NetConnection -ComputerName <target> -Port <port>
```

### 6. SAP-Specific Diagnostics
```powershell
# SAP Host Agent
& "C:\Program Files\SAP\hostctrl\exe\saphostexec" -status
& "C:\Program Files\SAP\hostctrl\exe\saphostexec" -function ListInstances

# SAP Control
& "C:\Program Files\SAP\hostctrl\exe\sapcontrol" -nr <instance> -function GetProcessList
& "C:\Program Files\SAP\hostctrl\exe\sapcontrol" -nr <instance> -function GetSystemInstanceList

# HANA on Windows (rare but possible)
# Check C:\usr\sap\<SID>\HDB<inst>\<host>\trace\
```

## Common Issues & Resolutions

### High CPU
| Cause | Check | Resolution |
|-------|-------|------------|
| SAP work processes | `sapcontrol -nr <inst> -function GetProcessList` | Check for stuck processes, long SQL |
| Antivirus scanning | `Get-MpPreference`, exclude SAP dirs | Add exclusions for `/usr/sap`, DB files |
| Windows Update | `Get-WindowsUpdateLog`, `wuauclt` | Schedule maintenance windows |
| Driver issues | `Driver Verifier`, `Event Viewer` | Update chipset, NIC, storage drivers |

### Memory Pressure
| Symptom | Check | Resolution |
|-------|-------|------------|
| Low available | `Available MBytes < 500MB` | Increase RAM, tune page file |
| Page file thrashing | `Pages/sec > 1000` | Increase RAM, fix memory leaks |
| Large pages | `LargePagesPerPage` registry | Enable for HANA/SQL Server |

### Disk Space
| Location | Check | Resolution |
|-------|-------|------------|
| `C:\` | `Get-Volume C` | Clean `C:\Windows\Temp`, `C:\Windows\Logs`, `C:\Windows\SoftwareDistribution` |
| SAP dirs | `Get-ChildItem C:\usr\sap -Recurse \| Measure-Object -Property Length -Sum` | Archive traces, rotate logs |
| Page file | `Get-CimInstance Win32_PageFileSetting` | Move to dedicated disk, size = RAM + 1GB |

### Service Failures
| Service | Check | Resolution |
|-------|-------|------------|
| SAPHostAgent | `Get-Service SAPHostAgent` | Reinstall: `saphostexec -install` |
| SAP Instance | `sapcontrol -nr <inst> -function StartInstance` | Check `dev_*` traces, shared memory |
| HANA | `sapcontrol -nr <inst> -function StartSystem HDB` | Check `nameserver`, `indexserver` traces |

## Windows-Specific SAP Tuning

### Registry Settings (`regedit` or PowerShell)
```powershell
# Memory management
Set-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management" -Name "LargeSystemCache" -Value 1 -Type DWord
Set-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management" -Name "DisablePagingExecutive" -Value 1 -Type DWord

# Network
Set-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters" -Name "TcpTimedWaitDelay" -Value 30 -Type DWord
Set-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters" -Name "MaxUserPort" -Value 65534 -Type DWord

# SAP Host Agent
Set-ItemProperty "HKLM:\SOFTWARE\SAP\SAPHostAgent" -Name "EnableTrace" -Value 0 -Type DWord
```

### Power Plans
```powershell
# High Performance for SAP
powercfg /setactive 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c  # High Performance
powercfg /change monitor-timeout-ac 0
powercfg /change standby-timeout-ac 0
```

### Windows Features for SAP
```powershell
# Required features
Enable-WindowsOptionalFeature -Online -FeatureName "NetFx3", "NetFx4Extended", "IIS-WebServerRole", "IIS-WebServer", "IIS-CommonHttpFeatures", "IIS-HttpRedirect", "IIS-ApplicationDevelopment", "IIS-ASPNET45", "IIS-NetFxExtensibility45", "IIS-ISAPIExtensions", "IIS-ISAPIFilter", "IIS-HealthAndDiagnostics", "IIS-HttpLogging", "IIS-LoggingLibraries", "IIS-RequestMonitor", "IIS-HttpTracing", "IIS-Security", "IIS-RequestFiltering", "IIS-Performance", "IIS-WebServerManagementTools", "IIS-ManagementConsole", "IIS-ManagementScriptingTools", "IIS-ManagementService", "WAS", "WAS-ProcessModel", "WAS-NetFxEnvironment", "WAS-ConfigurationAPI", "TelnetClient", "SNMP", "RSAT-AD-PowerShell", "RSAT-DHCP", "RSAT-DNS", "RSAT-File-Services", "RSAT-IPAM", "RSAT-Remote-Access", "RSAT-Sharing", "RSAT-WSUS"
```

## Windows Server Versions for SAP

### Windows Server 2022 (Recommended)
- Supported for SAP NetWeaver 7.5+, S/4HANA 2021+
- Windows Server 2022 Datacenter Azure Edition for cloud
- Hotpatching support (preview)

### Windows Server 2019
- Supported for SAP NetWeaver 7.4+, S/4HANA 1909+
- LTSC - 5 years mainstream + 5 years extended

### Windows Server 2016
- End of mainstream support Jan 2022
- Extended support until Jan 2027
- Migrate to 2019/2022

## Integration Notes
- Triggers on `windows` category or Windows-related tags
- Provides PowerShell commands for immediate diagnostics
- Includes SAP-specific Windows tuning
- Links to Microsoft and SAP documentation