---
name: resolution-quality
version: 1.0.0
description: Evaluate solution quality, verify completeness, and ensure best practices
trigger:
  - always
priority: 50
tools:
  - search_kb
  - get_ticket
required_permissions:
  - read
---

# Resolution Quality Skill

## Purpose
Evaluate the quality of proposed solutions before they are posted to tickets, ensuring accuracy, completeness, safety, and adherence to best practices.

## Evaluation Dimensions

### 1. Technical Accuracy (Weight: 25%)
- Solution steps are technically correct for the identified system/module
- References correct transaction codes, tables, programs
- Root cause analysis is sound and evidence-based
- No factually incorrect statements

### 2. Completeness (Weight: 20%)
- All necessary steps included (no gaps in resolution path)
- Prerequisites clearly stated (access, permissions, system state)
- Rollback/fallback procedures included where applicable
- Post-resolution verification steps provided

### 3. Relevance (Weight: 20%)
- Solution directly addresses the reported problem
- Addresses the specific error/message reported
- Appropriate for the identified system version
- Doesn't include irrelevant generic advice

### 4. Clarity & Actionability (Weight: 15%)
- Steps are numbered, sequential, unambiguous
- Technical terms explained or linked to documentation
- Screenshots/commands provided where helpful
- Estimated time/effort per step indicated

### 5. Evidence Support (Weight: 10%)
- Solution backed by KB entries or historical tickets
- References to SAP notes, documentation, or official sources
- Confidence score provided for each major step

### 6. Safety (Weight: 5%)
- No destructive actions without explicit warnings
- No direct table updates without SE16/SE16N warnings
- No transport requests without proper change management
- Data backup/verify steps before destructive operations

### 7. Tone & Professionalism (Weight: 5%)
- Professional, empathetic language
- No blame language ("user error", "mistake")
- Customer-ready language (no internal jargon in customer-facing parts)

## Quality Gates

### Minimum Thresholds
- **Overall Score**: ≥ 0.70 (70%) to auto-post
- **Critical Dimensions** (Accuracy, Safety): ≥ 0.80 each
- **Any dimension < 0.40**: Automatic flag for review

### Review Triggers
- Score between 0.60-0.70: Senior review required
- Safety score < 0.80: Mandatory senior review
- No KB evidence for critical steps: Flag for verification

## Evaluation Process

### 1. Automated Checks (Heuristic)
- Keyword matching for dangerous patterns
- Step count verification (minimum 3 steps for complex issues)
- Presence of prerequisites section
- Version-specific references check

### 2. LLM-as-Judge (When Enabled)
- Structured prompt with rubric
- Dimension-by-dimension scoring
- Specific issue identification
- Improvement suggestions

### 3. Evidence Verification
- Cross-reference solution steps with KB matches
- Verify transaction codes exist in target system
- Check SAP note references are valid

## Output
Returns quality assessment:
```json
{
  "overall_score": 0.82,
  "passed": true,
  "dimension_scores": {
    "accuracy": 0.85,
    "completeness": 0.80,
    "relevance": 0.90,
    "clarity": 0.85,
    "evidence_support": 0.75,
    "safety": 0.90,
    "tone": 0.85
  },
  "issues": [
    "Step 3 references table T001 without verifying client-specific customization"
  ],
  "suggestions": [
    "Add note to verify table T001 entries in client 100",
    "Include SE16N warning before table update"
  ],
  "requires_review": false
}
```

## Integration Notes
- Runs after solution generation (priority 50)
- Can block auto-posting if quality below threshold
- Issues/suggestions fed back to solution generator
- Results stored in pipeline context for audit

## Best Practices Enforced
- ✅ Numbered steps with clear actions
- ✅ Prerequisites section (access, backup, timing)
- ✅ Verification steps after each major action
- ✅ Rollback procedure for risky changes
- ✅ Version-specific caveats
- ✅ SE16N/SE38 warnings for direct updates
- ✅ Transport request requirement for config changes
- ❌ No "try this and see" language
- ❌ No unverified assumptions
- ❌ No internal team names in customer-facing content