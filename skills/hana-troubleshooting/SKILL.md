---
name: hana-troubleshooting
version: 1.0.0
description: SAP HANA database troubleshooting for performance, availability, and administration
trigger:
  - category: "hana"
  - tags: ["hana", "sap hana", "database", "db"]
  - condition: "system == 'SAP HANA'"
priority: 30
tools:
  - search_kb
  - search_similar_tickets
  - get_ticket
required_permissions:
  - read
---

# SAP HANA Troubleshooting Skill

## Purpose
Provide specialized troubleshooting for SAP HANA database issues including performance, memory, backup, replication, and administration.

## Scope
Covers HANA 2.0 SPS 04+ on-premise and cloud (SAP HANA Cloud).

## Common Issue Categories

### 1. Memory & Resource Management
- **Out of Memory (OOM)**: Global allocation limit reached
- **High Memory Usage**: Column store, row store, plan cache
- **CPU Saturation**: Expensive statements, missing indexes
- **Disk Full**: Log volume, data volume, trace files

### 2. Performance Issues
- **Slow Queries**: Long-running, high CPU, high memory
- **Plan Cache**: Suboptimal plans, cache misses
- **Index Issues**: Missing, fragmented, wrong type
- **Statistics**: Outdated, missing on large tables

### 3. Backup & Recovery
- **Backup Failures**: Incremental, differential, log backup
- **Recovery Issues**: Point-in-time, log replay, delta merge
- **Backup Performance**: Slow backups, network bottlenecks

### 4. High Availability & Replication
- **System Replication**: Sync/async, takeover, failback
- **Host Auto-Failover**: Configuration, testing, failover time
- **Read-Enabled Secondary**: Query routing, lag monitoring

### 5. Administration & Security
- **User Management**: Locked users, password policies, roles
- **Encryption**: Data volume, log volume, backup encryption
- **Auditing**: Policy configuration, log analysis
- **Licensing**: Memory enforcement, peak usage

## Diagnostic Procedures

### 1. Health Check Queries
```sql
-- Overall system health
SELECT * FROM SYS.M_SYSTEM_OVERVIEW;

-- Memory usage breakdown
SELECT * FROM M_MEMORY_OVERVIEW;

-- Expensive statements (last 24h)
SELECT * FROM M_EXPENSIVE_STATEMENTS 
WHERE START_TIME > ADD_DAYS(CURRENT_TIMESTAMP, -1)
ORDER BY EXECUTION_TIME DESC LIMIT 20;

-- Active threads/blocking
SELECT * FROM M_CONNECTIONS WHERE CONNECTION_STATUS = 'RUNNING';

-- Backup status
SELECT * FROM M_BACKUP_CATALOG 
WHERE ENTRY_TYPE_NAME = 'complete data backup' 
ORDER BY SYS_START_TIME DESC LIMIT 10;
```

### 2. Memory Analysis
```sql
-- Detailed memory by component
SELECT CATEGORY, ALLOCATED_SIZE/1024/1024/1024 AS GB 
FROM M_HEAP_MEMORY 
ORDER BY ALLOCATED_SIZE DESC;

-- Column store memory
SELECT HOST, SUM(MEMORY_SIZE_IN_TOTAL)/1024/1024/1024 AS GB
FROM M_CS_TABLES 
GROUP BY HOST;

-- Plan cache
SELECT * FROM M_SQL_PLAN_CACHE_OVERVIEW;
```

### 3. Performance Analysis
```sql
-- Missing indexes (tables with full scans)
SELECT SCHEMA_NAME, TABLE_NAME, RECORD_COUNT
FROM M_TABLES 
WHERE TABLE_TYPE = 'COLUMN' 
AND RECORD_COUNT > 1000000
AND NOT EXISTS (
  SELECT 1 FROM M_INDEXES i 
  WHERE i.SCHEMA_NAME = t.SCHEMA_NAME 
  AND i.TABLE_NAME = t.TABLE_NAME
);

-- Table statistics freshness
SELECT SCHEMA_NAME, TABLE_NAME, 
       LAST_ANALYZED, RECORD_COUNT
FROM M_TABLES 
WHERE TABLE_TYPE = 'COLUMN'
AND (LAST_ANALYZED IS NULL 
     OR LAST_ANALYZED < ADD_DAYS(CURRENT_DATE, -7));
```

### 4. Replication Monitoring
```sql
-- System replication status
SELECT * FROM M_SERVICE_REPLICATION;

-- Replication lag
SELECT REPLICATION_STATUS, 
       LOG_POSITION, 
       LAST_LOG_POSITION_TIME
FROM M_SERVICE_REPLICATION 
WHERE REPLICATION_STATUS != 'ACTIVE';
```

## Common Issues & Resolutions

### OOM (Out of Memory)
| Symptom | Cause | Resolution |
|---------|-------|------------|
| `Allocation failed` | Global allocation limit reached | 1. Check `global_allocation_limit` 2. Identify memory hogs via `M_HEAP_MEMORY` 3. Clear plan cache: `ALTER SYSTEM CLEAR SQL PLAN CACHE` 4. Trigger delta merge: `MERGE DELTA OF "<schema>"."<table>"` 5. Increase limit if hardware allows |

### Slow Query
| Symptom | Cause | Resolution |
|---------|-------|------------|
| High execution time | Missing index, bad plan | 1. Get execution plan: `EXPLAIN PLAN FOR <query>` 2. Check `M_EXPENSIVE_STATEMENTS` 3. Create missing indexes 4. Update statistics 5. Consider partition pruning |

### Backup Failure
| Symptom | Cause | Resolution |
|---------|-------|------------|
| `Backup failed: timeout` | Large DB, slow storage | 1. Use incremental/differential 2. Check backup destination I/O 3. Increase `backup_timeout` 4. Parallel backup channels |

### Replication Lag
| Symptom | Cause | Resolution |
|---------|-------|------------|
| Secondary lagging | Network, heavy load | 1. Check network latency 2. Monitor `M_SERVICE_REPLICATION` 3. Reduce primary load 4. Consider async mode for distance |

## Key Monitoring Views

| View | Purpose |
|------|---------|
| `M_SYSTEM_OVERVIEW` | Overall health |
| `M_MEMORY_OVERVIEW` | Memory summary |
| `M_EXPENSIVE_STATEMENTS` | Slow queries |
| `M_CONNECTIONS` | Active sessions |
| `M_SQL_PLAN_CACHE` | Plan cache health |
| `M_CS_TABLES` | Column store tables |
| `M_TABLE_STATISTICS` | Table stats |
| `M_BACKUP_CATALOG` | Backup history |
| `M_SERVICE_REPLICATION` | HA status |
| `M_DISKS` | Disk usage |
| `M_VOLUMES` | Volume details |
| `M_TRACEFILES` | Trace file list |

## Configuration Parameters

### Memory
```ini
# global.ini
[memorymanager]
global_allocation_limit = 90%  # % of physical RAM
statement_memory_limit = 10GB
```

### Backup
```ini
# global.ini
[backup]
enable_auto_log_backup = true
log_backup_timeout = 300
parallel_data_backup_backupint = 4
```

### Replication
```ini
# global.ini
[system_replication]
enable_full_sync = true
operation_mode = logreplay
```

## Version-Specific Notes

### HANA 2.0 SPS 06+
- Native encryption for data/log volumes
- Improved plan cache management
- Enhanced system replication (logreplay_readaccess)

### HANA Cloud
- Managed backup (no admin needed)
- Auto-scaling compute
- Built-in HA (multi-AZ)
- No OS access

## Integration Notes
- Triggers on `hana` category or HANA-related tags
- Provides SQL queries for immediate diagnostics
- Links to SAP Notes for known issues
- Includes configuration recommendations