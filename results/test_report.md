# Diagnostic test report

160 test cases: 160 passed, 0 failed, 0 skipped (Python 3.12.3, suite wall time 26.58 s).

| Suite | Scope | Passed | Total |
|---|---|---|---|
| `test_description.py` | Diagnostic description (YAML) and DID codecs | 11 | 11 |
| `test_doip.py` | DoIP entity and gateway routing | 20 | 20 |
| `test_dtc.py` | Fault memory: status byte, debounce, aging, healing | 17 | 17 |
| `test_isotp.py` | ISO-TP on the virtual CAN bus | 16 | 16 |
| `test_j1939.py` | J1939 identifiers, DM1, BAM | 9 | 9 |
| `test_lin.py` | LIN 2.x frame layer and coolant pump | 17 | 17 |
| `test_results_consistency.py` | Verification evidence and README numbers | 5 | 5 |
| `test_scenarios.py` | End-to-end fault injection over DoIP -> CAN/LIN | 13 | 13 |
| `test_uds_services.py` | UDS services and NRCs (in-process) | 36 | 36 |
| `test_xcp.py` | XCP on Ethernet (UDP) | 16 | 16 |

## Test cases

| Test case | Requirements | Result | Duration (s) |
|---|---|---|---|
| `test_bytes_and_array_codecs_check_length`<br>Raw-bytes DIDs pass through unchanged; wrong byte or value counts raise; unknown names raise KeyError. | SYS-012 | PASSED | 0.001 |
| `test_description_rejects_duplicate_did`<br>A DID defined twice for one ECU is a load error, not a silent override. | SYS-012 | PASSED | 0.038 |
| `test_description_rejects_undefined_snapshot_did`<br>A DTC whose snapshot record names an undefined DID is a load error. | SYS-006, SYS-012 | PASSED | 0.030 |
| `test_description_tables_loaded`<br>Three ECUs with DIDs, DTCs and routines; snapshot DIDs all defined. | SYS-012 | PASSED | 0.000 |
| `test_did_codec_clamps_and_checks_length`<br>Out-of-range values clamp to the raw type; wrong lengths raise. | SYS-012 | PASSED | 0.000 |
| `test_did_codec_roundtrip[bms-16385-384.2]`<br>encode() then decode() returns the physical value. | SYS-012 | PASSED | 0.000 |
| `test_did_codec_roundtrip[bms-16386-80.5]`<br>encode() then decode() returns the physical value. | SYS-012 | PASSED | 0.000 |
| `test_did_codec_roundtrip[bms-16388-value2]`<br>encode() then decode() returns the physical value. | SYS-012 | PASSED | 0.000 |
| `test_did_codec_roundtrip[bms-61840-VDSIM00000000E001]`<br>encode() then decode() returns the physical value. | SYS-012 | PASSED | 0.000 |
| `test_did_codec_roundtrip[inverter-20481--12.5]`<br>encode() then decode() returns the physical value. | SYS-012 | PASSED | 0.000 |
| `test_did_codec_roundtrip[inverter-20482-value5]`<br>encode() then decode() returns the physical value. | SYS-012 | PASSED | 0.000 |
| `test_ack_precedes_routed_response`<br>0x22 F190 to the BMS: 0x8002 ACK (code 0x00) arrives before the 0x8001 response. | SYS-026, SYS-028 | PASSED | 0.088 |
| `test_activation_sa_different_from_registered`<br>Re-activating a registered socket with another SA -> 0x02. | SYS-025 | PASSED | 0.083 |
| `test_alive_check_frees_dead_socket`<br>A registered tester that does not answer the alive check loses its slot to the new tester. | SYS-027 | PASSED | 0.285 |
| `test_alive_check_keeps_live_socket`<br>max_sockets=1: a second tester triggers an alive check; the live first tester keeps the slot. | SYS-027 | PASSED | 0.074 |
| `test_diag_before_activation_is_refused`<br>A diagnostic message on a socket without routing activation -> NACK 0x02, socket closed. | SYS-025 | PASSED | 0.076 |
| `test_entity_status_and_power_mode`<br>Entity status reports node type 0x00, max sockets 2, max data size; power mode ready. | SYS-026 | PASSED | 0.081 |
| `test_functional_request_fans_out`<br>3E 00 to functional address 0xE400 is answered by gateway, BMS and inverter. | SYS-019, SYS-028 | PASSED | 0.083 |
| `test_initial_inactivity_closes_socket`<br>A socket without routing activation is closed after the initial inactivity time (0.3 s). | SYS-027 | PASSED | 0.390 |
| `test_lost_communication_sets_gateway_dtc`<br>A deaf BMS (CAN rx disabled): tester times out and the gateway sets lost_comm_bms; recovery heals TF. | SYS-028 | PASSED | 0.485 |
| `test_nack_raises_in_uds_transport`<br>The UDS transport adapter surfaces a DoIP NACK as an exception. | SYS-026 | PASSED | 0.089 |
| `test_protocol_values_match_iso_13400_2`<br>Header bytes, payload types, routing activation and NACK codes have the ISO 13400-2 values. | SYS-025, SYS-026 | PASSED | 0.000 |
| `test_response_pending_forwarded`<br>BMS insulation routine over DoIP -> CAN: the 0x78 and the final response are both forwarded. | SYS-017, SYS-028 | PASSED | 0.383 |
| `test_routing_activation_codes`<br>SA 0x0E80 -> 0x10; SA 0x1234 -> 0x00 (closed); activation type 0x05 -> 0x06 (closed). | SYS-025 | PASSED | 0.081 |
| `test_same_sa_on_new_socket`<br>The same SA on a second socket: alive -> 0x03; after the first socket dies the SA moves. | SYS-027 | PASSED | 0.295 |
| `test_suppressed_tester_present_is_not_lost_comm`<br>3E 80 through the gateway: no response forwarded and no lost-communication DTC. | SYS-018, SYS-028 | PASSED | 0.529 |
| `test_tcp_header_errors`<br>Unknown payload type -> NACK 0x01 (kept open); bad length -> 0x04 and bad pattern -> 0x00 (closed). | SYS-026 | PASSED | 0.092 |
| `test_udp_header_errors`<br>Wrong inverse version -> generic NACK 0x00; unknown type -> 0x01; bad length -> 0x04. | SYS-024, SYS-026 | PASSED | 0.084 |
| `test_uds_over_doip_to_can_ecus`<br>UDS client over DoIP: BMS multi-frame DID (32 bytes on CAN), inverter VIN, gateway local DID. | SYS-022, SYS-028 | PASSED | 0.083 |
| `test_unknown_target_address`<br>Target 0x1234 is not routable -> NACK 0x03; the socket stays usable. | SYS-026 | PASSED | 0.078 |
| `test_vehicle_identification`<br>Plain, EID and VIN requests return VIN, LA 0x1000, EID, GID; mismatches stay silent. | SYS-024 | PASSED | 0.481 |
| `test_aging_clears_confirmed_after_three_clean_cycles`<br>Confirmed DTC with aging_cycles=3 ages out after 3 fault-free tested cycles. | SYS-004 | PASSED | 0.000 |
| `test_aging_restarts_on_new_failure`<br>A failure during aging resets the aging counter to 0. | SYS-004 | PASSED | 0.000 |
| `test_clear_all_and_single`<br>Clear single DTC, then all; unknown group is refused; status returns to 0x50. | SYS-001, SYS-008 | PASSED | 0.000 |
| `test_debounce_glitch_does_not_set_tf`<br>Two failing samples below threshold 3, then passes: testFailed never set. | SYS-002 | PASSED | 0.000 |
| `test_debounce_threshold_sets_failed_pending_and_confirmed`<br>Third failing sample qualifies the fault; confirm_cycles=1 confirms immediately. | SYS-002, SYS-003 | PASSED | 0.000 |
| `test_dtc_setting_off_freezes_status`<br>With DTC setting disabled, failing samples do not change the status. | SYS-021 | PASSED | 0.000 |
| `test_extended_data_counters`<br>Occurrence counter counts testFailed rising edges; FDC is +127 at qualified failure. | SYS-007 | PASSED | 0.000 |
| `test_initial_status_is_0x50`<br>Every DTC starts at 0x50 (TNCSLC|TNCTOC). | SYS-001 | PASSED | 0.000 |
| `test_mask_queries`<br>by_mask/count_by_mask select DTCs whose status AND mask is non-zero. | SYS-014 | PASSED | 0.000 |
| `test_no_warning_indicator_when_not_configured`<br>coolant_pump_fault is configured without warning indicator. | SYS-005 | PASSED | 0.000 |
| `test_pending_cleared_after_passed_cycle`<br>A pending (unconfirmed) DTC is cleared after a cycle that completes without failure. | SYS-003 | PASSED | 0.000 |
| `test_qualified_pass_clears_not_completed_bits`<br>A qualified pass from 0x50 gives status 0x00; a qualified failure gives 0x2F (+WIR 0x80 if set). | SYS-001, SYS-002 | PASSED | 0.000 |
| `test_snapshot_first_and_latest`<br>Record 0x01 keeps the first occurrence, record 0x02 follows the latest occurrence. | SYS-006 | PASSED | 0.000 |
| `test_status_bit_positions`<br>Status bits sit at the ISO 14229-1 positions: TF 0x01 ... WIR 0x80. | SYS-001 | PASSED | 0.000 |
| `test_two_cycle_confirmation`<br>cell_undervoltage (confirm_cycles=2) is pending after cycle 1, confirmed in cycle 2. | SYS-003 | PASSED | 0.000 |
| `test_untested_cycle_does_not_age`<br>A cycle where the monitor never ran does not advance aging. | SYS-004 | PASSED | 0.000 |
| `test_warning_indicator_heals_after_two_cycles`<br>WIR is set on confirmation and cleared after healing_cycles=2 clean cycles; CDTC stays. | SYS-005 | PASSED | 0.000 |
| `test_flow_control_wait_then_continue`<br>Receiver answers the FF with two FC WAIT frames, then CTS: the sender waits and completes. | SYS-022 | PASSED | 0.007 |
| `test_length_limits`<br>Empty and >4095-byte messages are refused. | SYS-022 | PASSED | 0.003 |
| `test_missing_consecutive_frame_times_out`<br>A dropped CF leaves the receiver waiting; it aborts after N_Cr (0.2 s). | SYS-023 | PASSED | 0.416 |
| `test_missing_flow_control_times_out`<br>Peer never answers the FF with FC: sender aborts after N_Bs (0.2 s). | SYS-023 | PASSED | 0.205 |
| `test_multi_frame_roundtrip[300-0]`<br>FF + CF segmentation with block size and flow control; frame count matches the formula. | SYS-022 | PASSED | 0.004 |
| `test_multi_frame_roundtrip[4095-32]`<br>FF + CF segmentation with block size and flow control; frame count matches the formula. | SYS-022 | PASSED | 0.012 |
| `test_multi_frame_roundtrip[4095-8]`<br>FF + CF segmentation with block size and flow control; frame count matches the formula. | SYS-022 | PASSED | 0.023 |
| `test_multi_frame_roundtrip[62-8]`<br>FF + CF segmentation with block size and flow control; frame count matches the formula. | SYS-022 | PASSED | 0.004 |
| `test_multi_frame_roundtrip[8-8]`<br>FF + CF segmentation with block size and flow control; frame count matches the formula. | SYS-022 | PASSED | 0.004 |
| `test_new_frame_interrupts_reception`<br>An SF or a new FF during a multi-frame reception replaces it (N_UNEXP_PDU); FF < 8 bytes is ignored. | SYS-023 | PASSED | 0.227 |
| `test_overflow_flow_control_aborts_sender`<br>FC with FlowStatus OVERFLOW aborts the transmission. | SYS-023 | PASSED | 0.005 |
| `test_single_frame`<br>A 7-byte message travels as one padded single frame. | SYS-022 | PASSED | 0.003 |
| `test_stmin_encoding`<br>STmin byte encoding: 0x00-0x7F ms, 0xF1-0xF9 x100 us, reserved -> 127 ms. | SYS-022 | PASSED | 0.000 |
| `test_stmin_respected`<br>Receiver STmin of 5 ms spaces 9 CFs by at least 8 x 5 ms. | SYS-022 | PASSED | 0.045 |
| `test_too_many_flow_control_waits_abort`<br>More consecutive FC WAIT frames than max_wait_frames (2) abort the transmission. | SYS-023 | PASSED | 0.305 |
| `test_wrong_sequence_number_aborts`<br>A CF with a corrupted sequence number aborts reception: nothing is delivered. | SYS-023 | PASSED | 0.305 |
| `test_bam_frames_and_reassembly`<br>A 10-byte DM1 becomes TP.CM(BAM, 10 bytes, 2 packets) + 2 TP.DT; the receiver reassembles it. | SYS-039 | PASSED | 0.000 |
| `test_bam_receiver_errors`<br>Out-of-order TP.DT and a T1 (750 ms) gap abort the session. | SYS-039 | PASSED | 0.000 |
| `test_dm1_broadcast_with_bam_on_network`<br>Two active inverter faults -> DM1 every 1 s via BAM with 50-200 ms TP.DT gaps; EEC1 every 100 ms. | SYS-037, SYS-039 | PASSED | 2.718 |
| `test_dm1_encoding`<br>SPN 520200 FMI 0 OC 3 packs as 08 F0 E0 03 (19-bit SPN, 5-bit FMI); no DTC -> zero DTC. | SYS-039 | PASSED | 0.000 |
| `test_parse_identifier[217056256-expected0]`<br>29-bit IDs decode to (priority, PGN, SA, DA) for PDU1 and PDU2 formats. | SYS-038 | PASSED | 0.001 |
| `test_parse_identifier[417988857-expected3]`<br>29-bit IDs decode to (priority, PGN, SA, DA) for PDU1 and PDU2 formats. | SYS-038 | PASSED | 0.001 |
| `test_parse_identifier[419351279-expected1]`<br>29-bit IDs decode to (priority, PGN, SA, DA) for PDU1 and PDU2 formats. | SYS-038 | PASSED | 0.000 |
| `test_parse_identifier[485294063-expected2]`<br>29-bit IDs decode to (priority, PGN, SA, DA) for PDU1 and PDU2 formats. | SYS-038 | PASSED | 0.000 |
| `test_spn_190_decode`<br>SPN 190 bytes 4-5 at 0.125 rpm/bit: 0x1F40 -> 1000 rpm; 0xFFFF -> not available. | SYS-038 | PASSED | 0.000 |
| `test_classic_and_enhanced_checksum`<br>Classic checksum over data only for 0x3C; enhanced includes the PID for other frames. | SYS-033 | PASSED | 0.000 |
| `test_corrupted_checksum_detected_by_subscriber`<br>Corrupting the checksum of the master's 0x20 command sets the pump's response_error bit. | SYS-033 | PASSED | 0.000 |
| `test_frame_time_and_schedule_slots`<br>T_frame_max(8 bytes) at 19.2 kbit/s = 9.04 ms fits the 10 ms schedule slots. | SYS-033, SYS-034 | PASSED | 0.000 |
| `test_node_configuration_read_by_identifier`<br>0x3C [NAD 06 B2 00 ...] -> 0x3D [NAD 06 F2 supplier function variant]. | SYS-034 | PASSED | 0.000 |
| `test_protected_identifier[0-128]`<br>PID parity bits match the LIN 2.x table for representative IDs. | SYS-033 | PASSED | 0.000 |
| `test_protected_identifier[1-193]`<br>PID parity bits match the LIN 2.x table for representative IDs. | SYS-033 | PASSED | 0.000 |
| `test_protected_identifier[16-80]`<br>PID parity bits match the LIN 2.x table for representative IDs. | SYS-033 | PASSED | 0.000 |
| `test_protected_identifier[32-32]`<br>PID parity bits match the LIN 2.x table for representative IDs. | SYS-033 | PASSED | 0.000 |
| `test_protected_identifier[33-97]`<br>PID parity bits match the LIN 2.x table for representative IDs. | SYS-033 | PASSED | 0.001 |
| `test_protected_identifier[60-60]`<br>PID parity bits match the LIN 2.x table for representative IDs. | SYS-033 | PASSED | 0.000 |
| `test_protected_identifier[61-125]`<br>PID parity bits match the LIN 2.x table for representative IDs. | SYS-033 | PASSED | 0.001 |
| `test_protected_identifier[63-191]`<br>PID parity bits match the LIN 2.x table for representative IDs. | SYS-033 | PASSED | 0.000 |
| `test_pump_internal_fault_sets_bms_dtc`<br>Pump dry-run flag in two consecutive status frames -> coolant_pump_fault confirmed. | SYS-035 | PASSED | 0.000 |
| `test_pump_no_response_sets_bms_dtc`<br>Silent pump: 5 missed status frames (100 ms of 20 ms polls) -> lin_pump_no_response confirmed. | SYS-035 | PASSED | 0.001 |
| `test_schedule_drives_pump`<br>Hot cells (45 degC) make the master command 4000 rpm; the pump speed DID follows. | SYS-034 | PASSED | 0.004 |
| `test_sleep_and_wakeup_without_false_dtc`<br>Go-to-sleep silences the bus for 2 s with no LIN DTC; a pump wakeup resumes polling after 100 ms. | SYS-034 | PASSED | 0.002 |
| `test_wrong_parity_rejected`<br>A PID with a flipped parity bit is rejected; IDs above 63 are invalid. | SYS-033 | PASSED | 0.000 |
| `test_candump_log_format`<br>The session log uses the candump -L line format and contains UDS on 0x7E1/0x7E9. | SYS-040 | PASSED | 0.001 |
| `test_committed_results_are_consistent`<br>Committed summary, per-test results and trace matrix describe the same run; reports exist. | SYS-040 | PASSED | 0.027 |
| `test_doorstop_requirements_all_traced_by_this_suite`<br>Every active doorstop requirement is referenced by at least one collected test case. | SYS-040 | PASSED | 0.023 |
| `test_measurements_within_requirement_limits`<br>Committed measurements respect the requirement limits (0x78 within P2, DAQ within 10 %, BAM 50-200 ms). | SYS-040 | PASSED | 0.000 |
| `test_readme_results_block_matches_committed_results`<br>The generated README results block equals a fresh render from results/*.json. | SYS-040 | PASSED | 0.001 |
| `test_aging_and_healing_over_doip`<br>Over-temperature removed: WIR heals after 2 clean cycles, CDTC ages out after 3. | SYS-004, SYS-005, SYS-028 | PASSED | 0.391 |
| `test_bms_status_timeout_detected_by_inverter`<br>BMS stops its 20 ms status frame -> inverter lost_comm_bms within 0.5 s; restored -> TF clears. | SYS-037 | PASSED | 0.490 |
| `test_cell_overtemperature_drives_pump_and_dtc`<br>Cell at 65 degC -> 9A024B; pump speed DID follows the hotter pack. | SYS-036 | PASSED | 0.379 |
| `test_cell_overvoltage_seen_over_doip`<br>Cell 7 at 4.31 V -> 9A0117 confirmed with WIR; snapshot shows pack voltage incl. the fault. | SYS-006, SYS-028, SYS-036 | PASSED | 0.132 |
| `test_cell_undervoltage_two_cycle_confirmation`<br>Cell 2 at 2.5 V: pending in cycle 1, confirmed after the fault repeats in cycle 2. | SYS-003, SYS-036 | PASSED | 0.124 |
| `test_clear_over_doip_redetects_active_fault`<br>Clear all DTCs over DoIP while the insulation fault persists: it returns after debounce. | SYS-008, SYS-028 | PASSED | 0.183 |
| `test_corrupted_can_frame_in_response`<br>BMS consecutive frame with a corrupted sequence number: gateway ISO-TP aborts, tester times out. | SYS-023, SYS-028 | PASSED | 0.490 |
| `test_insulation_fault_and_measurement_routine`<br>Insulation 300 kOhm -> 9A0311; the measurement routine (with 0x78) reports 300 kOhm. | SYS-016, SYS-036 | PASSED | 0.428 |
| `test_lin_pump_faults_reach_tester`<br>Silent LIN pump and a pump dry-run flag both appear as BMS DTCs read over DoIP. | SYS-028, SYS-035 | PASSED | 0.286 |
| `test_motor_overtemperature_over_doip`<br>Motor forced to 170 degC -> 9B014B with snapshot motor temperature 170.0 degC. | SYS-015, SYS-037 | PASSED | 0.137 |
| `test_phase_overcurrent_single_sample`<br>Phase U forced to 700 A (limit 600 A, debounce 1) -> 9B0219 confirmed. | SYS-037 | PASSED | 0.079 |
| `test_uds_write_of_calibration_limit`<br>UDS 0x2E on DID 0x5010 lowers the motor over-temperature limit to 60 degC -> DTC sets. | SYS-013, SYS-037 | PASSED | 0.138 |
| `test_wrong_key_nrc_forwarded`<br>A wrong SecurityAccess key to the inverter over DoIP -> NRC 0x35 forwarded by the gateway. | SYS-011, SYS-028 | PASSED | 0.082 |
| `test_clear_dtc_and_redetect`<br>Clear all -> 0x54 and status 0x50; a persisting fault is detected again. | SYS-008 | PASSED | 0.006 |
| `test_clear_unknown_group`<br>Clearing an unknown group -> 0x31; wrong length -> 0x13. | SYS-008 | PASSED | 0.006 |
| `test_control_dtc_setting`<br>85 02 freezes the fault memory while a fault is injected; 85 01 resumes it. | SYS-021 | PASSED | 0.007 |
| `test_control_dtc_setting_subfunctions`<br>85 03 -> 0x12; 85 82 (suppressPosRsp) switches DTC setting off without a response. | SYS-019, SYS-021 | PASSED | 0.156 |
| `test_dtc_setting_reenabled_on_default_session`<br>Returning to the default session turns DTC setting back on. | SYS-009, SYS-021 | PASSED | 0.006 |
| `test_ecu_reset`<br>11 01 -> 51 01; afterwards default session and locked. | SYS-020 | PASSED | 0.006 |
| `test_ecu_reset_length_error_keeps_session`<br>11 01 with an extra byte -> 0x13 and the ECU is not reset. | SYS-019, SYS-020 | PASSED | 0.006 |
| `test_functional_addressing_suppresses_nrcs`<br>Functionally addressed 0x23 / 0x3E 0x01 / unknown DID produce no response at all. | SYS-019 | PASSED | 0.407 |
| `test_programming_session_only_from_extended`<br>Default -> programming is refused with 0x7E; extended -> programming is accepted. | SYS-009 | PASSED | 0.006 |
| `test_read_did_errors`<br>Unknown DID -> 0x31; odd length -> 0x13; unknown DIDs are skipped if one is known. | SYS-012 | PASSED | 0.006 |
| `test_read_dtc_count_and_list`<br>After an injected over-temperature: count(0x08)=1 and list(0x09) contains 9A024B status 0x2F|WIR. | SYS-014 | PASSED | 0.007 |
| `test_read_dtc_info_errors`<br>Unknown DTC / record -> 0x31; unsupported sub-function -> 0x12; bad length -> 0x13. | SYS-015 | PASSED | 0.006 |
| `test_read_dtc_info_length_errors`<br>19 without a sub-function, or 19 01 without a status mask -> 0x13. | SYS-014, SYS-019 | PASSED | 0.007 |
| `test_read_extended_data`<br>0x19 0x06 0xFF returns occurrence 1, aging 0, FDC 127. | SYS-007, SYS-015 | PASSED | 0.006 |
| `test_read_identification_dids`<br>VIN, serial and software version decode to the configured strings. | SYS-012 | PASSED | 0.006 |
| `test_read_multiple_dids_multi_frame`<br>One 0x22 request for 3 DIDs returns 2+32+2+32+2+2 bytes in one response. | SYS-012, SYS-022 | PASSED | 0.006 |
| `test_read_snapshot_record`<br>0x19 0x04 returns record 0x01 with the 3 snapshot DIDs captured at failure time. | SYS-006, SYS-015 | PASSED | 0.006 |
| `test_response_pending_repeated_before_p2star`<br>With P2* = 0.2 s a 300 ms routine gets at least 2 x 0x78 spaced < P2* (repeat at 0.8 x P2*). | SYS-017 | PASSED | 0.306 |
| `test_routine_preconditions`<br>Default session -> 0x7F; security-protected routine locked -> 0x33; results first -> 0x24. | SYS-016 | PASSED | 0.129 |
| `test_routine_start_stop`<br>Cell balancing: start -> 71 01, stop -> 71 02, second stop -> 0x24. | SYS-016 | PASSED | 0.006 |
| `test_routine_with_response_pending`<br>Insulation measurement (300 ms) -> 0x78 within P2 (50 ms), final 71 01 0201 00 07D0. | SYS-016, SYS-017 | PASSED | 0.306 |
| `test_s3_timeout_returns_to_default_and_relocks`<br>With S3 = 0.3 s and no traffic the session falls back to default and security re-locks. | SYS-010 | PASSED | 0.457 |
| `test_security_invalid_key_attempts_and_delay`<br>Wrong key -> 0x35, 0x35, then 0x36; requestSeed during delay -> 0x37; after delay OK. | SYS-011 | PASSED | 0.357 |
| `test_security_send_key_format_errors`<br>sendKey for an unsupported level -> 0x12; key of the wrong length -> 0x13; a valid key still unlocks. | SYS-011, SYS-019 | PASSED | 0.006 |
| `test_security_sequence_and_session_errors`<br>sendKey without seed -> 0x24; 0x27 in default session -> 0x7F; level 0x03 -> 0x12. | SYS-011 | PASSED | 0.006 |
| `test_security_unlock_with_demo_key`<br>requestSeed -> 4-byte seed; sendKey(demo_key) -> 67 02; second requestSeed -> zero seed. | SYS-011 | PASSED | 0.006 |
| `test_session_change_relocks_security`<br>Changing session locks security again. | SYS-009, SYS-011 | PASSED | 0.006 |
| `test_session_control_bad_subfunction_and_length`<br>Unknown session 0x05 -> 0x12, extra byte -> 0x13. | SYS-009, SYS-019 | PASSED | 0.006 |
| `test_session_control_timing_parameters`<br>0x10 0x03 -> 50 03 00 32 01 F4 (P2 = 50 ms, P2* = 5000 ms in 10 ms units). | SYS-009 | PASSED | 0.006 |
| `test_tester_present`<br>3E 00 -> 7E 00; 3E 80 -> no response; 3E 01 -> 0x12. | SYS-018 | PASSED | 0.156 |
| `test_tester_present_keeps_session_alive`<br>TesterPresent (suppressed) every 0.05 s keeps the extended session for 0.8 s > S3 (0.3 s). | SYS-010, SYS-018 | PASSED | 3.211 |
| `test_tester_present_length_errors`<br>3E without a sub-function or with an extra byte -> 0x13. | SYS-018, SYS-019 | PASSED | 0.006 |
| `test_unsupported_service`<br>SID 0x23 (not implemented) -> 0x11. | SYS-019 | PASSED | 0.006 |
| `test_write_and_read_back_bytes_did`<br>Programming date F199 (raw 4 bytes, security 0x01) is written and read back unchanged. | SYS-013 | PASSED | 0.006 |
| `test_write_did_preconditions`<br>Default session -> 0x7F; extended but locked -> 0x33; read-only -> 0x31; bad length -> 0x13. | SYS-013 | PASSED | 0.006 |
| `test_write_limit_changes_monitor`<br>Lowering the OV limit to 3.65 V makes healthy 3.70 V cells fail the over-voltage monitor. | SYS-013, SYS-036 | PASSED | 0.006 |
| `test_calibration_changes_dtc_threshold`<br>Motor at 130 degC passes with limit 150; after DOWNLOAD of 120.0 the over-temp DTC sets. | SYS-031, SYS-037 | PASSED | 0.063 |
| `test_connect_and_status`<br>CONNECT returns CAL/PAG + DAQ resources, Intel byte order, MAX_CTO 255 / MAX_DTO 1024. | SYS-029 | PASSED | 0.063 |
| `test_daq_configuration_errors`<br>Dynamic DAQ rejects out-of-order, out-of-range and oversized configuration steps. | SYS-032 | PASSED | 0.066 |
| `test_daq_prescaler`<br>Prescaler 5 on the 10 ms event: one DTO per 5 events, median period 50 ms. | SYS-032 | PASSED | 2.264 |
| `test_daq_processor_and_event_info`<br>Dynamic DAQ, timestamps supported, 2 event channels (10 ms, 100 ms). | SYS-032 | PASSED | 0.062 |
| `test_daq_rates`<br>10 ms and 100 ms DAQ lists for 2 s: median period within 10 % of nominal, no lost packets. | SYS-032 | PASSED | 2.266 |
| `test_daq_resolution_and_clock`<br>Resolution info reports a 4-byte, 1 us timestamp; GET_DAQ_CLOCK advances with host time. | SYS-032 | PASSED | 0.114 |
| `test_daq_sequence_errors`<br>ALLOC_ODT before ALLOC_DAQ -> ERR_SEQUENCE; WRITE_DAQ outside memory -> ERR_OUT_OF_RANGE. | SYS-032 | PASSED | 0.062 |
| `test_disconnected_slave_ignores_commands`<br>Before CONNECT (and after DISCONNECT) the slave does not answer other commands. | SYS-029 | PASSED | 0.466 |
| `test_download_outside_calibration_is_write_protected`<br>DOWNLOAD into measurement RAM (0x1000) -> ERR_WRITE_PROTECTED; memory unchanged. | SYS-031 | PASSED | 0.062 |
| `test_first_pid_counts_odts_of_previous_lists`<br>With 2 ODTs in DAQ list 0, list 1 starts at absolute ODT number (PID) 2. | SYS-032 | PASSED | 0.061 |
| `test_pyxcp_master_interoperability`<br>The open-source pyxcp master connects, reads status, SHORT_UPLOADs and DOWNLOADs a calibration. | SYS-029, SYS-030, SYS-031 | PASSED | 0.166 |
| `test_short_upload_and_upload_measurements`<br>SHORT_UPLOAD and SET_MTA+UPLOAD read the live memory image. | SYS-030 | PASSED | 0.062 |
| `test_transfer_size_and_syntax_errors`<br>UPLOAD / SHORT_UPLOAD above MAX_CTO-1 -> OUT_OF_RANGE; short DOWNLOAD or truncated UPLOAD -> CMD_SYNTAX. | SYS-030, SYS-031 | PASSED | 0.062 |
| `test_unknown_command`<br>An unimplemented command (0xD2 PROGRAM_START) -> ERR_CMD_UNKNOWN. | SYS-029 | PASSED | 0.065 |
| `test_upload_out_of_range`<br>Addresses outside 0x1000..0x2FFF -> ERR_OUT_OF_RANGE. | SYS-030 | PASSED | 0.062 |
