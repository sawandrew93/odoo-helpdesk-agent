---
name: sap-b1-troubleshooting
version: 1.0.0
description: SAP Business One troubleshooting procedures and common issues
trigger:
  - category: "sap_b1"
  - tags: ["sap", "b1", "sbo", "business one"]
  - condition: "system == 'SAP Business One'"
priority: 30
tools:
  - search_kb
  - search_similar_tickets
  - get_ticket
required_permissions:
  - read
---

# SAP Business One Troubleshooting Skill

## Purpose
Provide specialized troubleshooting guidance for SAP Business One (SAP B1) issues including common errors, performance problems, integration issues, and version-specific considerations.

## Scope
Covers SAP Business One versions 9.x, 10.x, and cloud deployments.

## Common Issue Categories

### 1. Database & Performance
- **HANA DB Issues**: Memory alerts, long-running queries, backup failures
- **SQL Server Issues**: Locking/blocking, index fragmentation, log file growth
- **Performance**: Slow queries, report timeouts, DI-API slowness

### 2. Client & Connectivity
- **B1 Client**: Won't launch, crashes, font issues, layout problems
- **Service Layer**: 500 errors, timeouts, authentication failures
- **DI-API**: Connection failures, COM errors, license issues

### 3. Functional Modules
- **Financials**: G/L posting errors, currency issues, period-end close
- **Sales/AR**: A/R invoice errors, credit limit, payment processing
- **Purchasing/AP**: PO creation, GRPO, A/P invoice, landed costs
- **Inventory**: Stock transfers, valuation, serial/batch management
- **Production**: Work orders, BOM issues, MRP errors

### 4. Integration & Customization
- **SDK/DI-API**: Custom add-on errors, event handlers, UDO issues
- **B1iF/B1WS**: Integration scenario failures, mapping errors
- **REST API**: Service Layer OData errors, batch processing
- **Email/Alerts**: SMTP failures, alert not triggering

## Diagnostic Procedures

### 1. Version & Patch Identification
```
# Check B1 version
SELECT * FROM OADM
# Check patch level
SELECT * FROM OADM WHERE "PatchNumber" = '...'
```

### 2. Log Analysis
**Key Log Locations:**
- **B1 Server**: `C:\Program Files\SAP\SAP Business One\Log\`
- **Service Layer**: `C:\Program Files\SAP\SAP Business One\ServiceLayer\logs\`
- **DI-API**: Event Viewer → Applications → SAP Business One
- **HANA**: `/usr/sap/<SID>/HDB<instance>/trace/`

**Key Log Files:**
- `B1Server.log` - Core server events
- `SLD.log` - System Landscape Directory
- `License.log` - Licensing issues
- `ServiceLayer.log` - REST API requests

### 3. Common Error Codes & Resolutions

| Error | Cause | Resolution |
|-------|-------|------------|
| **-1000** | DI-API connection failed | Check SLD, license, server service |
| **-2035** | Object not found | Verify object exists, check permissions |
| **-5002** | Mandatory field missing | Check required fields in UDF/UDO |
| **-6000** | Database error | Check HANA/SQL logs, locks |
| **-1111** | License exceeded | Check license count, inactive users |
| **SLD_001** | SLD registration failed | Restart SLD service, check DNS |

### 3. Performance Troubleshooting
1. **Identify slow queries**: HANA `M_EXPENSIVE_STATEMENTS` or SQL Profiler
2. **Check indexes**: `SELECT * FROM SYS.INDEXES WHERE TABLE_NAME = '...'`
3. **Analyze statistics**: `CALL SYS.UPDATE_STATISTICS('SCHEMA', 'TABLE')`
4. **Review B1 client trace**: Enable trace in B1 Client → Help → Trace

## Version-Specific Notes

### SAP B1 10.0 (FP 2208+)
- Service Layer v2 (OData v4)
- HANA 2.0 SPS 06+ required
- New REST API endpoints

### SAP B1 9.3 (FP 2211+)
- Last major 9.x release
- Service Layer v1 deprecated path
- SQL Server 2019 support

### Cloud Deployment (SAP B1 Cloud)
- Limited DI-API access
- Service Layer primary interface
- No direct DB access
- Managed HANA backup

## Troubleshooting Checklists

### Client Won't Launch
1. Check .NET Framework 4.8+
2. Clear `%LOCALAPPDATA%\SAP\SAP Business One\`
3. Verify `B1Localization.xml` not corrupted
4. Check antivirus exclusions for B1 folder
5. Run as Administrator once

### Service Layer 500 Errors
1. Check `ServiceLayer.log` for stack trace
2. Verify HANA connection pool not exhausted
3. Restart Service Layer service
4. Check memory/CPU on server

### DI-API Connection Issues
1. Verify SLD reachable: `https://<server>:40000/b1s/v1/`
2. Check company DB exists in SLD
3. Confirm user has `DI_API` permission
4. Test with `DIAPI_Test.exe` tool

## Integration Notes
- Triggers on `sap_b1` category or B1-related tags
- Provides version-specific guidance
- Links to relevant SAP Notes/KBAs
- Includes log file locations for quick access