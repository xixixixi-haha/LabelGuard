// Subset of schemas/contract.json checked by tests/test_http.py.
export const definitions = {
  "Id": {
    "type": "string",
    "pattern": "^[A-Za-z0-9_-]{1,64}$"
  },
  "Section": {
    "type": "string",
    "enum": [
      "name",
      "ingredients",
      "declarations",
      "nutrition",
      "other"
    ]
  },
  "ReadStatus": {
    "type": "string",
    "enum": [
      "readable",
      "partial",
      "missing"
    ]
  },
  "Sections": {
    "type": "object",
    "properties": {
      "ingredients": {
        "$ref": "#/$defs/ReadStatus"
      },
      "declarations": {
        "$ref": "#/$defs/ReadStatus"
      },
      "nutrition": {
        "$ref": "#/$defs/ReadStatus"
      }
    },
    "required": [
      "ingredients",
      "declarations",
      "nutrition"
    ],
    "additionalProperties": false
  },
  "Nutrient": {
    "type": "string",
    "enum": [
      "energy",
      "protein",
      "fat",
      "saturated_fat",
      "carbohydrate",
      "sugar",
      "sodium",
      "fiber",
      "other"
    ]
  },
  "Basis": {
    "type": "string",
    "enum": [
      "per_100g",
      "per_100ml",
      "per_serving",
      "unknown"
    ]
  },
  "Mode": {
    "type": "string",
    "enum": [
      "general",
      "personal",
      "family"
    ]
  },
  "Task": {
    "type": "string",
    "enum": [
      "analyze",
      "compare",
      "follow_up"
    ]
  },
  "ResultStatus": {
    "type": "string",
    "enum": [
      "complete",
      "partial",
      "needs_input"
    ]
  },
  "ScreenStatus": {
    "type": "string",
    "enum": [
      "detected",
      "potential",
      "not_detected",
      "unknown"
    ]
  },
  "ProfileContext": {
    "type": "object",
    "properties": {
      "profile_id": {
        "$ref": "#/$defs/Id"
      },
      "allergen_focus": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Id"
        },
        "minItems": 0,
        "maxItems": 20
      },
      "ingredient_focus": {
        "type": "array",
        "items": {
          "type": "string",
          "minLength": 1,
          "maxLength": 100
        },
        "minItems": 0,
        "maxItems": 20
      },
      "nutrition_focus": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Nutrient"
        },
        "minItems": 0,
        "maxItems": 8
      }
    },
    "required": [
      "profile_id",
      "allergen_focus",
      "ingredient_focus",
      "nutrition_focus"
    ],
    "additionalProperties": false
  },
  "Profile": {
    "type": "object",
    "properties": {
      "profile_id": {
        "$ref": "#/$defs/Id"
      },
      "nickname": {
        "type": "string",
        "minLength": 1,
        "maxLength": 40
      },
      "is_demo": {
        "type": "boolean"
      },
      "allergen_focus": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Id"
        },
        "minItems": 0,
        "maxItems": 20
      },
      "ingredient_focus": {
        "type": "array",
        "items": {
          "type": "string",
          "minLength": 1,
          "maxLength": 100
        },
        "minItems": 0,
        "maxItems": 20
      },
      "nutrition_focus": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Nutrient"
        },
        "minItems": 0,
        "maxItems": 8
      }
    },
    "required": [
      "profile_id",
      "nickname",
      "is_demo",
      "allergen_focus",
      "ingredient_focus",
      "nutrition_focus"
    ],
    "additionalProperties": false
  },
  "Source": {
    "type": "object",
    "properties": {
      "source_id": {
        "$ref": "#/$defs/Id"
      },
      "sha256": {
        "type": "string",
        "pattern": "^[a-f0-9]{64}$"
      }
    },
    "required": [
      "source_id",
      "sha256"
    ],
    "additionalProperties": false
  },
  "Observation": {
    "type": "object",
    "properties": {
      "section": {
        "type": "string",
        "enum": [
          "ingredients",
          "declarations",
          "nutrition"
        ]
      },
      "name": {
        "type": "string",
        "minLength": 1,
        "maxLength": 200
      },
      "text": {
        "type": "string",
        "minLength": 1,
        "maxLength": 1500
      },
      "source_ids": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Id"
        },
        "minItems": 0,
        "maxItems": 6
      },
      "declaration_kind": {
        "anyOf": [
          {
            "type": "string",
            "enum": [
              "contains",
              "may_contain",
              "other"
            ]
          },
          {
            "type": "null"
          }
        ]
      },
      "nutrient": {
        "anyOf": [
          {
            "$ref": "#/$defs/Nutrient"
          },
          {
            "type": "null"
          }
        ]
      },
      "amount": {
        "anyOf": [
          {
            "type": "number",
            "minimum": 0
          },
          {
            "type": "null"
          }
        ]
      },
      "unit": {
        "anyOf": [
          {
            "type": "string",
            "minLength": 1,
            "maxLength": 24
          },
          {
            "type": "null"
          }
        ]
      },
      "basis": {
        "anyOf": [
          {
            "$ref": "#/$defs/Basis"
          },
          {
            "type": "null"
          }
        ]
      },
      "serving_amount": {
        "anyOf": [
          {
            "type": "number",
            "minimum": 0
          },
          {
            "type": "null"
          }
        ]
      },
      "serving_unit": {
        "anyOf": [
          {
            "type": "string",
            "enum": [
              "g",
              "mL"
            ]
          },
          {
            "type": "null"
          }
        ]
      },
      "nrv_percent": {
        "anyOf": [
          {
            "type": "number",
            "minimum": 0
          },
          {
            "type": "null"
          }
        ]
      }
    },
    "required": [
      "section",
      "name",
      "text",
      "source_ids",
      "declaration_kind",
      "nutrient",
      "amount",
      "unit",
      "basis",
      "serving_amount",
      "serving_unit",
      "nrv_percent"
    ],
    "additionalProperties": false
  },
  "Field": {
    "type": "object",
    "properties": {
      "field_id": {
        "$ref": "#/$defs/Id"
      },
      "origin": {
        "type": "string",
        "enum": [
          "image",
          "user_edit"
        ]
      },
      "original_text": {
        "anyOf": [
          {
            "type": "string",
            "minLength": 1,
            "maxLength": 1500
          },
          {
            "type": "null"
          }
        ]
      },
      "observation": {
        "$ref": "#/$defs/Observation"
      }
    },
    "required": [
      "field_id",
      "origin",
      "original_text",
      "observation"
    ],
    "additionalProperties": false
  },
  "Issue": {
    "type": "object",
    "properties": {
      "section": {
        "$ref": "#/$defs/Section"
      },
      "code": {
        "type": "string",
        "enum": [
          "missing",
          "unclear",
          "conflict",
          "missing_unit",
          "unsupported",
          "other"
        ]
      },
      "message": {
        "type": "string",
        "minLength": 1,
        "maxLength": 500
      },
      "source_ids": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Id"
        },
        "minItems": 0,
        "maxItems": 6
      }
    },
    "required": [
      "section",
      "code",
      "message",
      "source_ids"
    ],
    "additionalProperties": false
  },
  "Label": {
    "type": "object",
    "properties": {
      "product_id": {
        "$ref": "#/$defs/Id"
      },
      "revision": {
        "type": "integer",
        "minimum": 1
      },
      "name": {
        "anyOf": [
          {
            "type": "string",
            "minLength": 1,
            "maxLength": 200
          },
          {
            "type": "null"
          }
        ]
      },
      "sections": {
        "$ref": "#/$defs/Sections"
      },
      "sources": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Source"
        },
        "minItems": 1,
        "maxItems": 6
      },
      "fields": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Field"
        },
        "minItems": 0,
        "maxItems": 300
      },
      "issues": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Issue"
        },
        "minItems": 0,
        "maxItems": 50
      }
    },
    "required": [
      "product_id",
      "revision",
      "name",
      "sections",
      "sources",
      "fields",
      "issues"
    ],
    "additionalProperties": false
  },
  "LabelVersion": {
    "type": "object",
    "properties": {
      "product_id": {
        "$ref": "#/$defs/Id"
      },
      "revision": {
        "type": "integer",
        "minimum": 1
      }
    },
    "required": [
      "product_id",
      "revision"
    ],
    "additionalProperties": false
  },
  "Usage": {
    "type": "object",
    "properties": {
      "input_tokens": {
        "anyOf": [
          {
            "type": "integer",
            "minimum": 0
          },
          {
            "type": "null"
          }
        ]
      },
      "output_tokens": {
        "anyOf": [
          {
            "type": "integer",
            "minimum": 0
          },
          {
            "type": "null"
          }
        ]
      },
      "cost": {
        "anyOf": [
          {
            "type": "number",
            "minimum": 0
          },
          {
            "type": "null"
          }
        ]
      },
      "currency": {
        "anyOf": [
          {
            "type": "string",
            "enum": [
              "CNY",
              "USD"
            ]
          },
          {
            "type": "null"
          }
        ]
      },
      "cost_kind": {
        "type": "string",
        "enum": [
          "reported",
          "estimated",
          "unavailable"
        ]
      }
    },
    "required": [
      "input_tokens",
      "output_tokens",
      "cost",
      "currency",
      "cost_kind"
    ],
    "additionalProperties": false
  },
  "TraceEvent": {
    "type": "object",
    "properties": {
      "event_id": {
        "$ref": "#/$defs/Id"
      },
      "kind": {
        "type": "string",
        "enum": [
          "route",
          "model",
          "tool",
          "verify",
          "fallback",
          "reuse"
        ]
      },
      "name": {
        "type": "string",
        "minLength": 1,
        "maxLength": 100
      },
      "origin": {
        "type": "string",
        "enum": [
          "program",
          "model",
          "fallback"
        ]
      },
      "status": {
        "type": "string",
        "enum": [
          "ok",
          "skipped",
          "error"
        ]
      },
      "duration_ms": {
        "type": "integer",
        "minimum": 0
      },
      "model": {
        "anyOf": [
          {
            "type": "string",
            "minLength": 1,
            "maxLength": 160
          },
          {
            "type": "null"
          }
        ]
      },
      "usage": {
        "anyOf": [
          {
            "$ref": "#/$defs/Usage"
          },
          {
            "type": "null"
          }
        ]
      },
      "detail": {
        "anyOf": [
          {
            "type": "string",
            "minLength": 1,
            "maxLength": 300
          },
          {
            "type": "null"
          }
        ]
      }
    },
    "required": [
      "event_id",
      "kind",
      "name",
      "origin",
      "status",
      "duration_ms",
      "model",
      "usage",
      "detail"
    ],
    "additionalProperties": false
  },
  "ParseResponse": {
    "type": "object",
    "properties": {
      "request_id": {
        "$ref": "#/$defs/Id"
      },
      "status": {
        "$ref": "#/$defs/ResultStatus"
      },
      "label": {
        "$ref": "#/$defs/Label"
      },
      "trace": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/TraceEvent"
        },
        "minItems": 0,
        "maxItems": 100
      }
    },
    "required": [
      "request_id",
      "status",
      "label",
      "trace"
    ],
    "additionalProperties": false
  },
  "Message": {
    "type": "object",
    "properties": {
      "role": {
        "type": "string",
        "enum": [
          "user",
          "assistant"
        ]
      },
      "content": {
        "type": "string",
        "minLength": 1,
        "maxLength": 2000
      }
    },
    "required": [
      "role",
      "content"
    ],
    "additionalProperties": false
  },
  "AnalyzeRequest": {
    "type": "object",
    "properties": {
      "request_id": {
        "$ref": "#/$defs/Id"
      },
      "task": {
        "$ref": "#/$defs/Task"
      },
      "mode": {
        "$ref": "#/$defs/Mode"
      },
      "labels": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Label"
        },
        "minItems": 1,
        "maxItems": 2
      },
      "profiles": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/ProfileContext"
        },
        "minItems": 0,
        "maxItems": 5
      },
      "question": {
        "anyOf": [
          {
            "type": "string",
            "minLength": 1,
            "maxLength": 800
          },
          {
            "type": "null"
          }
        ]
      },
      "messages": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Message"
        },
        "minItems": 0,
        "maxItems": 6
      }
    },
    "required": [
      "request_id",
      "task",
      "mode",
      "labels",
      "profiles",
      "question",
      "messages"
    ],
    "additionalProperties": false
  },
  "EvidenceRef": {
    "type": "object",
    "properties": {
      "product_id": {
        "$ref": "#/$defs/Id"
      },
      "field_ids": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Id"
        },
        "minItems": 0,
        "maxItems": 300
      },
      "rule_ids": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Id"
        },
        "minItems": 0,
        "maxItems": 30
      }
    },
    "required": [
      "product_id",
      "field_ids",
      "rule_ids"
    ],
    "additionalProperties": false
  },
  "Claim": {
    "type": "object",
    "properties": {
      "text": {
        "type": "string",
        "minLength": 1,
        "maxLength": 800
      },
      "evidence": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/EvidenceRef"
        },
        "minItems": 1,
        "maxItems": 10
      }
    },
    "required": [
      "text",
      "evidence"
    ],
    "additionalProperties": false
  },
  "IngredientNote": {
    "type": "object",
    "properties": {
      "field_id": {
        "$ref": "#/$defs/Id"
      },
      "kind": {
        "type": "string",
        "enum": [
          "fact",
          "declaration",
          "explanation"
        ]
      },
      "text": {
        "type": "string",
        "minLength": 1,
        "maxLength": 500
      },
      "rule_ids": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Id"
        },
        "minItems": 0,
        "maxItems": 30
      }
    },
    "required": [
      "field_id",
      "kind",
      "text",
      "rule_ids"
    ],
    "additionalProperties": false
  },
  "NutritionValue": {
    "type": "object",
    "properties": {
      "field_id": {
        "$ref": "#/$defs/Id"
      },
      "nutrient": {
        "$ref": "#/$defs/Nutrient"
      },
      "value": {
        "anyOf": [
          {
            "type": "number",
            "minimum": 0
          },
          {
            "type": "null"
          }
        ]
      },
      "unit": {
        "anyOf": [
          {
            "type": "string",
            "minLength": 1,
            "maxLength": 24
          },
          {
            "type": "null"
          }
        ]
      },
      "basis": {
        "$ref": "#/$defs/Basis"
      },
      "value_status": {
        "type": "string",
        "enum": [
          "available",
          "unavailable"
        ]
      },
      "reference_note": {
        "anyOf": [
          {
            "type": "string",
            "minLength": 1,
            "maxLength": 500
          },
          {
            "type": "null"
          }
        ]
      },
      "rule_ids": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Id"
        },
        "minItems": 0,
        "maxItems": 30
      }
    },
    "required": [
      "field_id",
      "nutrient",
      "value",
      "unit",
      "basis",
      "value_status",
      "reference_note",
      "rule_ids"
    ],
    "additionalProperties": false
  },
  "ProductReport": {
    "type": "object",
    "properties": {
      "product_id": {
        "$ref": "#/$defs/Id"
      },
      "ingredient_notes": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/IngredientNote"
        },
        "minItems": 0,
        "maxItems": 300
      },
      "nutrition_values": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/NutritionValue"
        },
        "minItems": 0,
        "maxItems": 300
      }
    },
    "required": [
      "product_id",
      "ingredient_notes",
      "nutrition_values"
    ],
    "additionalProperties": false
  },
  "ScreeningItem": {
    "type": "object",
    "properties": {
      "focus_type": {
        "type": "string",
        "enum": [
          "allergen",
          "ingredient"
        ]
      },
      "focus_value": {
        "type": "string",
        "minLength": 1,
        "maxLength": 100
      },
      "status": {
        "$ref": "#/$defs/ScreenStatus"
      },
      "field_ids": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Id"
        },
        "minItems": 0,
        "maxItems": 300
      },
      "rule_ids": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Id"
        },
        "minItems": 0,
        "maxItems": 30
      },
      "explanation": {
        "type": "string",
        "minLength": 1,
        "maxLength": 500
      }
    },
    "required": [
      "focus_type",
      "focus_value",
      "status",
      "field_ids",
      "rule_ids",
      "explanation"
    ],
    "additionalProperties": false
  },
  "ProfileReport": {
    "type": "object",
    "properties": {
      "product_id": {
        "$ref": "#/$defs/Id"
      },
      "profile_id": {
        "$ref": "#/$defs/Id"
      },
      "screening": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/ScreeningItem"
        },
        "minItems": 0,
        "maxItems": 40
      },
      "nutrition_field_ids": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Id"
        },
        "minItems": 0,
        "maxItems": 300
      }
    },
    "required": [
      "product_id",
      "profile_id",
      "screening",
      "nutrition_field_ids"
    ],
    "additionalProperties": false
  },
  "Difference": {
    "type": "object",
    "properties": {
      "nutrient": {
        "$ref": "#/$defs/Nutrient"
      },
      "field_a_id": {
        "anyOf": [
          {
            "$ref": "#/$defs/Id"
          },
          {
            "type": "null"
          }
        ]
      },
      "field_b_id": {
        "anyOf": [
          {
            "$ref": "#/$defs/Id"
          },
          {
            "type": "null"
          }
        ]
      },
      "basis": {
        "$ref": "#/$defs/Basis"
      },
      "unit": {
        "anyOf": [
          {
            "type": "string",
            "minLength": 1,
            "maxLength": 24
          },
          {
            "type": "null"
          }
        ]
      },
      "value_a": {
        "anyOf": [
          {
            "type": "number",
            "minimum": 0
          },
          {
            "type": "null"
          }
        ]
      },
      "value_b": {
        "anyOf": [
          {
            "type": "number",
            "minimum": 0
          },
          {
            "type": "null"
          }
        ]
      },
      "delta_b_minus_a": {
        "anyOf": [
          {
            "type": "number"
          },
          {
            "type": "null"
          }
        ]
      },
      "status": {
        "type": "string",
        "enum": [
          "comparable",
          "unavailable"
        ]
      },
      "note": {
        "anyOf": [
          {
            "type": "string",
            "minLength": 1,
            "maxLength": 500
          },
          {
            "type": "null"
          }
        ]
      }
    },
    "required": [
      "nutrient",
      "field_a_id",
      "field_b_id",
      "basis",
      "unit",
      "value_a",
      "value_b",
      "delta_b_minus_a",
      "status",
      "note"
    ],
    "additionalProperties": false
  },
  "MemberSummary": {
    "type": "object",
    "properties": {
      "profile_id": {
        "$ref": "#/$defs/Id"
      },
      "claims": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Claim"
        },
        "minItems": 0,
        "maxItems": 10
      }
    },
    "required": [
      "profile_id",
      "claims"
    ],
    "additionalProperties": false
  },
  "Comparison": {
    "type": "object",
    "properties": {
      "product_a_id": {
        "$ref": "#/$defs/Id"
      },
      "product_b_id": {
        "$ref": "#/$defs/Id"
      },
      "differences": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Difference"
        },
        "minItems": 0,
        "maxItems": 30
      },
      "claims": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Claim"
        },
        "minItems": 0,
        "maxItems": 20
      },
      "member_summaries": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/MemberSummary"
        },
        "minItems": 0,
        "maxItems": 5
      }
    },
    "required": [
      "product_a_id",
      "product_b_id",
      "differences",
      "claims",
      "member_summaries"
    ],
    "additionalProperties": false
  },
  "Clarification": {
    "type": "object",
    "properties": {
      "product_id": {
        "$ref": "#/$defs/Id"
      },
      "section": {
        "$ref": "#/$defs/Section"
      },
      "question": {
        "type": "string",
        "minLength": 1,
        "maxLength": 300
      }
    },
    "required": [
      "product_id",
      "section",
      "question"
    ],
    "additionalProperties": false
  },
  "AnalysisResult": {
    "type": "object",
    "properties": {
      "request_id": {
        "$ref": "#/$defs/Id"
      },
      "status": {
        "$ref": "#/$defs/ResultStatus"
      },
      "task": {
        "$ref": "#/$defs/Task"
      },
      "mode": {
        "$ref": "#/$defs/Mode"
      },
      "label_versions": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/LabelVersion"
        },
        "minItems": 1,
        "maxItems": 2
      },
      "product_reports": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/ProductReport"
        },
        "minItems": 0,
        "maxItems": 2
      },
      "profile_reports": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/ProfileReport"
        },
        "minItems": 0,
        "maxItems": 10
      },
      "comparison": {
        "anyOf": [
          {
            "$ref": "#/$defs/Comparison"
          },
          {
            "type": "null"
          }
        ]
      },
      "claims": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Claim"
        },
        "minItems": 0,
        "maxItems": 20
      },
      "clarifications": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Clarification"
        },
        "minItems": 0,
        "maxItems": 20
      },
      "notice": {
        "type": "string",
        "minLength": 1,
        "maxLength": 500
      },
      "trace": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/TraceEvent"
        },
        "minItems": 0,
        "maxItems": 100
      }
    },
    "required": [
      "request_id",
      "status",
      "task",
      "mode",
      "label_versions",
      "product_reports",
      "profile_reports",
      "comparison",
      "claims",
      "clarifications",
      "notice",
      "trace"
    ],
    "additionalProperties": false
  },
  "FocusOption": {
    "type": "object",
    "properties": {
      "id": {
        "$ref": "#/$defs/Id"
      },
      "label": {
        "type": "string",
        "minLength": 1,
        "maxLength": 100
      }
    },
    "required": [
      "id",
      "label"
    ],
    "additionalProperties": false
  },
  "ExampleProduct": {
    "type": "object",
    "properties": {
      "slot": {
        "type": "string",
        "enum": [
          "A",
          "B"
        ]
      },
      "image_paths": {
        "type": "array",
        "items": {
          "type": "string",
          "minLength": 1,
          "maxLength": 300
        },
        "minItems": 1,
        "maxItems": 3
      }
    },
    "required": [
      "slot",
      "image_paths"
    ],
    "additionalProperties": false
  },
  "Example": {
    "type": "object",
    "properties": {
      "example_id": {
        "$ref": "#/$defs/Id"
      },
      "title": {
        "type": "string",
        "minLength": 1,
        "maxLength": 100
      },
      "products": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/ExampleProduct"
        },
        "minItems": 1,
        "maxItems": 2
      }
    },
    "required": [
      "example_id",
      "title",
      "products"
    ],
    "additionalProperties": false
  },
  "Catalog": {
    "type": "object",
    "properties": {
      "allergen_options": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/FocusOption"
        },
        "minItems": 0,
        "maxItems": 100
      },
      "nutrition_options": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/FocusOption"
        },
        "minItems": 0,
        "maxItems": 20
      },
      "demo_profiles": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Profile"
        },
        "minItems": 3,
        "maxItems": 3
      },
      "examples": {
        "type": "array",
        "items": {
          "$ref": "#/$defs/Example"
        },
        "minItems": 0,
        "maxItems": 3
      }
    },
    "required": [
      "allergen_options",
      "nutrition_options",
      "demo_profiles",
      "examples"
    ],
    "additionalProperties": false
  }
};
