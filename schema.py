JSON_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        # ============ СУЩЕСТВУЮЩИЕ РАЗДЕЛЫ ============
        "document_context": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "org_full": {"type": "string"},
                "org_short": {"type": "string"},
                "org_inn_kpp": {"type": "string"},
                "org_address": {"type": "string"},
                "org_phone_email": {"type": "string"},
                "approver_title": {"type": "string"},
                "approver_name": {"type": "string"},
                "developer_title": {"type": "string"},
                "developer_title2": {"type": "string"},
                "developer_name": {"type": "string"},
                "date_str": {"type": "string"},
                "system_name_nom": {"type": "string"},
                "system_name_rod": {"type": "string"},
                "category": {
                    "type": "string",
                    "enum": ["I (первая)", "II (вторая)", "III (третья)"],
                    "default": "I (первая)"
                },
                "coef_kuf": {"type": ["string", "number"]},
                "coef_kms": {"type": ["string", "number"]},
                "coef_kinf": {"type": ["string", "number"]},
                "sheet_stage": {"type": "string"},
                "sheet_page": {"type": ["string", "integer"]},
                "sheet_pages": {"type": ["string", "integer"]}
            }
        },
        "project": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "project_code": {"type": "string", "minLength": 1},
                "project_title": {"type": "string", "minLength": 1},
                "site_title": {"type": ["string", "null"]},
                "designer": {"type": ["string", "null"]},
                "customer": {"type": ["string", "null"]},
                "executor": {"type": "string", "default": "ООО «Азимут»"},
                "category": {"type": "string", "enum": ["I", "II", "III"], "default": "II"}
            },
            "required": ["project_code", "project_title"]
        },
        "equipment": {
            "type": "array",
            "minItems": 0,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "equipment_type": dict(type="string", enum=[
                        "switch", "router", "sfp", "pdu", "ups", "voip_phone",
                        "din_panel", "ground_busbar", "breaker", "socket_din",
                        "other", "cctv", "cabinet", "cable_management",
                        "access_control", "computer", "ntp-clock", "vms_server", "license", "camera", "nvr", "dvr",
                        "arm_workstation", "video_wall", "outdoor_cabinet", "media_converter", "wireless_ap", "storage",
                        "power_supply", "aps", "detector"
                    ]),
                    "priority": {"type": "integer", "minimum": 1, "maximum": 40},
                    "vendor": {"type": "string"},
                    "name": {"type": "string", "minLength": 1},
                    "model_or_code": {"type": "string"},
                    "description": {"type": "string", "maxLength": 180},
                    "quantity": {"type": "integer", "minimum": 1},
                    "port_count": {"type": "integer", "minimum": 0, "default": 0},
                    "ferp": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "code": {"type": "string", "pattern": r"^ФЕРп\s?\d{2}-\d{2}-\d{3}-\d{2}$"},
                                "title": {"type": "string", "minLength": 3}
                            },
                            "required": ["code", "title"]
                        }
                    },
                    "work": {"type": "string", "maxLength": 300},
                    "attributes": {"type": "object", "additionalProperties": True}
                },
                "required": ["equipment_type", "name", "quantity", "priority"]
            }
        },
        "summaries": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "total_switch_ports": {"type": "integer", "minimum": 0},
                "channel_totals": {
                    "type": "object",
                    "properties": {
                        "ki": {"type": "integer", "minimum": 0},
                        "ku": {"type": "integer", "minimum": 0},
                        "total": {"type": "integer", "minimum": 0}
                    },
                    "required": ["ki", "ku", "total"]
                },
                "channel_components": {
                    "type": "object",
                    "properties": {
                        "switch_data_ports": {"type": "integer", "minimum": 0},
                        "logical_mgmt_ports": {"type": "integer", "minimum": 0},
                        "voip_phones": {"type": "integer", "minimum": 0},
                        "ups_units": {"type": "integer", "minimum": 0},
                        "other_channels": {"type": "integer", "minimum": 0}
                    }
                },
                "ferp_channels_summary": {
                    "type": "object",
                    "properties": {
                        "category": {"type": "string"},
                        "base_code": {"type": "string"},
                        "base_limit": {"type": "integer"},
                        "extra_code": {"type": "string"},
                        "extra_channels": {"type": "integer"},
                        "notes": {"type": "string"}
                    }
                },
                "cable_sections_totals": {
                    "type": "object",
                    "properties": {
                        "scs_lines": {"type": "integer", "minimum": 0},
                        "insulation_sections": {"type": "integer", "minimum": 0},
                        "link_lines": {"type": "integer", "minimum": 0},
                        "video_coax_lines": {"type": "integer", "minimum": 0},
                        "optical_lines":{"type": "integer", "minimum": 0}
                    },
                    "required": ["scs_lines", "insulation_sections", "link_lines", "video_coax_lines"]
                },
                "notes": {"type": "string"}
            },
            "required": ["total_switch_ports"]
        },
        "tables": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "equipment_3_1": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "n": {"type": "integer", "minimum": 1},
                            "title": {"type": "string"},
                            "type_or_model": {"type": "string"},
                            "work": {"type": "string"}
                        },
                        "required": ["n", "title", "type_or_model", "work"]
                    }
                },
                "calc_4_1": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "n": {"type": "integer", "minimum": 1},
                            "item": {"type": "string"},
                            "qty": {"type": "integer", "minimum": 1},
                            "rationale": {"type": "string"},
                            "ki": {"type": "integer", "minimum": 0},
                            "ku": {"type": "integer", "minimum": 0},
                        },
                        "required": ["n", "item", "qty", "rationale", "ki", "ku"]
                    }
                },
                "ferp_4_2": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "code": {"type": "string"},
                            "title": {"type": "string"},
                            "unit": {"type": "string"},
                            "qty": {"type": ["integer", "number"], "minimum": 0},
                            "rationale": {"type": "string"}
                        },
                        "required": ["code", "title", "unit", "qty", "rationale"]
                    }
                },
                "cable_sections": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "integer", "minimum": 1},
                            "trace_id": {"type": "string"},
                            "system": {"type": "string"},
                            "cable_type": {"type": "string"},
                            "length_m": {"type": "number", "minimum": 0},
                            "pairs_or_cores": {"type": "integer", "minimum": 1},
                            "endpoints": {"type": "string"},
                            "is_scs_line": {"type": "boolean"},
                            "needs_insulation_test": {"type": "boolean"},
                            "rationale": {"type": "string"}
                        },

                        "required": [
                            "id", "system", "cable_type", "length_m",
                            "pairs_or_cores", "endpoints", "is_scs_line",
                            "needs_insulation_test"
                        ]
                    }
                },
                "cable_journal": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "trace_id": {"type": "string"},
                            "start_point": {"type": "string"},
                            "end_point": {"type": "string"},
                            "cable_mark": {"type": "string"},
                            "length_m": {"type": "number", "minimum": 0},
                            "cable_type": {"type": "string"},
                            "pairs_or_cores": {"type": "integer"},
                            "notes": {"type": "string"}
                        },
                        "required": ["trace_id", "start_point", "end_point", "cable_mark", "length_m"]
                    }
                }
            },
            "required": ["equipment_3_1", "calc_4_1", "ferp_4_2", "cable_sections"]
        },
    }
}