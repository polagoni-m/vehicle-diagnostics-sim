# Requirement trace matrix

40 requirements (doorstop document `SYS`), 160 test cases, 203 requirement links. Requirements with all linked test cases passing: 40/40.

Untraced requirements: 0. Orphan test cases: 0. Unknown requirement IDs: 0. Failed test cases: 0.

| ID | Level | Requirement | Tests (passed/total) | Status |
|---|---|---|---|---|
| SYS-001 | 1.1 | DTC status byte | 4/4 | PASS |
| SYS-002 | 1.2 | Fault debouncing | 3/3 | PASS |
| SYS-003 | 1.3 | Pending and confirmed DTC | 4/4 | PASS |
| SYS-004 | 1.4 | DTC aging | 4/4 | PASS |
| SYS-005 | 1.5 | Warning indicator healing | 3/3 | PASS |
| SYS-006 | 1.6 | Snapshot records | 4/4 | PASS |
| SYS-007 | 1.7 | Extended data records | 2/2 | PASS |
| SYS-008 | 1.8 | Clear diagnostic information | 4/4 | PASS |
| SYS-009 | 2.1 | Diagnostic session control | 5/5 | PASS |
| SYS-010 | 2.2 | S3 session timeout | 2/2 | PASS |
| SYS-011 | 2.3 | Security access | 6/6 | PASS |
| SYS-012 | 2.4 | Read data by identifier | 14/14 | PASS |
| SYS-013 | 2.5 | Write data by identifier | 4/4 | PASS |
| SYS-014 | 2.6 | ReadDTCInformation count and list | 3/3 | PASS |
| SYS-015 | 2.7 | ReadDTCInformation snapshot and extended data | 4/4 | PASS |
| SYS-016 | 2.8 | Routine control | 4/4 | PASS |
| SYS-017 | 2.9 | Response pending | 3/3 | PASS |
| SYS-018 | 2.10 | Tester present | 4/4 | PASS |
| SYS-019 | 2.11 | General negative responses | 9/9 | PASS |
| SYS-020 | 2.12 | ECU reset | 2/2 | PASS |
| SYS-021 | 2.13 | Control DTC setting | 4/4 | PASS |
| SYS-022 | 3.1 | ISO-TP segmentation | 12/12 | PASS |
| SYS-023 | 3.2 | ISO-TP error handling | 7/7 | PASS |
| SYS-024 | 4.1 | DoIP vehicle identification | 2/2 | PASS |
| SYS-025 | 4.2 | DoIP routing activation | 4/4 | PASS |
| SYS-026 | 4.3 | DoIP diagnostic message acknowledgement | 7/7 | PASS |
| SYS-027 | 4.4 | DoIP alive check and inactivity | 4/4 | PASS |
| SYS-028 | 4.5 | Gateway routing | 12/12 | PASS |
| SYS-029 | 5.1 | XCP connection | 4/4 | PASS |
| SYS-030 | 5.2 | XCP measurement upload | 4/4 | PASS |
| SYS-031 | 5.3 | XCP calibration download | 4/4 | PASS |
| SYS-032 | 5.4 | XCP DAQ | 7/7 | PASS |
| SYS-033 | 6.1 | LIN frame layer | 12/12 | PASS |
| SYS-034 | 6.2 | LIN schedule, sleep and wakeup | 4/4 | PASS |
| SYS-035 | 6.3 | LIN fault propagation | 3/3 | PASS |
| SYS-036 | 7.1 | BMS monitors | 5/5 | PASS |
| SYS-037 | 7.2 | Inverter monitors | 6/6 | PASS |
| SYS-038 | 8.1 | J1939 identifiers | 5/5 | PASS |
| SYS-039 | 8.2 | J1939 DM1 and BAM | 4/4 | PASS |
| SYS-040 | 9.1 | Verification evidence | 5/5 | PASS |

## Test cases per requirement

### SYS-001 DTC status byte

Each ECU shall keep an ISO 14229-1 status byte for every configured DTC, report a status availability mask of 0xFF, and start every DTC at status 0x50 (testNotCompletedSinceLastClear and testNotCompletedThisOperationCycle) after power-up of an empty fault memory and after a clear.

- `tests/test_dtc.py::test_clear_all_and_single`
- `tests/test_dtc.py::test_initial_status_is_0x50`
- `tests/test_dtc.py::test_qualified_pass_clears_not_completed_bits`
- `tests/test_dtc.py::test_status_bit_positions`

### SYS-002 Fault debouncing

A DTC shall become testFailed only after its configured number of consecutive failing monitor samples (debounce threshold); fewer failing samples followed by passing samples shall not set testFailed.

- `tests/test_dtc.py::test_debounce_glitch_does_not_set_tf`
- `tests/test_dtc.py::test_debounce_threshold_sets_failed_pending_and_confirmed`
- `tests/test_dtc.py::test_qualified_pass_clears_not_completed_bits`

### SYS-003 Pending and confirmed DTC

The first qualified failure in an operation cycle shall set pendingDTC; confirmedDTC shall be set once the DTC has failed in its configured number of operation cycles (confirmation threshold).

- `tests/test_dtc.py::test_debounce_threshold_sets_failed_pending_and_confirmed`
- `tests/test_dtc.py::test_pending_cleared_after_passed_cycle`
- `tests/test_dtc.py::test_two_cycle_confirmation`
- `tests/test_scenarios.py::test_cell_undervoltage_two_cycle_confirmation`

### SYS-004 DTC aging

A confirmed DTC shall be cleared (aged out) after its configured number of consecutive operation cycles that completed the test without failure; a failure in between shall restart the aging counter.

- `tests/test_dtc.py::test_aging_clears_confirmed_after_three_clean_cycles`
- `tests/test_dtc.py::test_aging_restarts_on_new_failure`
- `tests/test_dtc.py::test_untested_cycle_does_not_age`
- `tests/test_scenarios.py::test_aging_and_healing_over_doip`

### SYS-005 Warning indicator healing

warningIndicatorRequested shall be set with confirmation for DTCs configured to request it and cleared after the configured number of fault-free operation cycles (healing).

- `tests/test_dtc.py::test_no_warning_indicator_when_not_configured`
- `tests/test_dtc.py::test_warning_indicator_heals_after_two_cycles`
- `tests/test_scenarios.py::test_aging_and_healing_over_doip`

### SYS-006 Snapshot records

On a testFailed rising edge the ECU shall store the DTC's configured snapshot DIDs: record 0x01 holds the first occurrence and is never overwritten until clear, record 0x02 holds the most recent occurrence.

- `tests/test_description.py::test_description_rejects_undefined_snapshot_did`
- `tests/test_dtc.py::test_snapshot_first_and_latest`
- `tests/test_scenarios.py::test_cell_overvoltage_seen_over_doip`
- `tests/test_uds_services.py::test_read_snapshot_record`

### SYS-007 Extended data records

The ECU shall provide extended data record 0x01 (occurrence counter), 0x02 (aging counter) and 0x03 (fault detection counter, signed) per DTC; 0xFF shall return all records.

- `tests/test_dtc.py::test_extended_data_counters`
- `tests/test_uds_services.py::test_read_extended_data`

### SYS-008 Clear diagnostic information

Service 0x14 shall clear all DTCs for group 0xFFFFFF or a single DTC by number and reply 0x54; an unknown group shall be rejected with NRC 0x31; a fault still present shall be detected again after clear.

- `tests/test_dtc.py::test_clear_all_and_single`
- `tests/test_scenarios.py::test_clear_over_doip_redetects_active_fault`
- `tests/test_uds_services.py::test_clear_dtc_and_redetect`
- `tests/test_uds_services.py::test_clear_unknown_group`

### SYS-009 Diagnostic session control

Service 0x10 shall switch between default (0x01), programming (0x02) and extended (0x03) sessions and return P2server_max in ms and P2*server_max in 10 ms units; programming session shall only be entered from the extended session (else NRC 0x7E).

- `tests/test_uds_services.py::test_dtc_setting_reenabled_on_default_session`
- `tests/test_uds_services.py::test_programming_session_only_from_extended`
- `tests/test_uds_services.py::test_session_change_relocks_security`
- `tests/test_uds_services.py::test_session_control_bad_subfunction_and_length`
- `tests/test_uds_services.py::test_session_control_timing_parameters`

### SYS-010 S3 session timeout

A non-default session shall fall back to the default session and re-lock security access when no request is received for S3server; TesterPresent shall keep the session alive.

- `tests/test_uds_services.py::test_s3_timeout_returns_to_default_and_relocks`
- `tests/test_uds_services.py::test_tester_present_keeps_session_alive`

### SYS-011 Security access

Service 0x27 shall implement seed/key level 0x01 with a documented demo key algorithm: a wrong key returns NRC 0x35, sendKey without a seed returns NRC 0x24, the third consecutive wrong key returns NRC 0x36 and starts a delay during which requestSeed returns NRC 0x37; an already unlocked level returns a zero seed.

- `tests/test_scenarios.py::test_wrong_key_nrc_forwarded`
- `tests/test_uds_services.py::test_security_invalid_key_attempts_and_delay`
- `tests/test_uds_services.py::test_security_send_key_format_errors`
- `tests/test_uds_services.py::test_security_sequence_and_session_errors`
- `tests/test_uds_services.py::test_security_unlock_with_demo_key`
- `tests/test_uds_services.py::test_session_change_relocks_security`

### SYS-012 Read data by identifier

Service 0x22 shall return one or more DIDs from the diagnostic description in one response; an unknown DID returns NRC 0x31 and an odd request length returns NRC 0x13.

- `tests/test_description.py::test_bytes_and_array_codecs_check_length`
- `tests/test_description.py::test_description_rejects_duplicate_did`
- `tests/test_description.py::test_description_rejects_undefined_snapshot_did`
- `tests/test_description.py::test_description_tables_loaded`
- `tests/test_description.py::test_did_codec_clamps_and_checks_length`
- `tests/test_description.py::test_did_codec_roundtrip[bms-16385-384.2]`
- `tests/test_description.py::test_did_codec_roundtrip[bms-16386-80.5]`
- `tests/test_description.py::test_did_codec_roundtrip[bms-16388-value2]`
- `tests/test_description.py::test_did_codec_roundtrip[bms-61840-VDSIM00000000E001]`
- `tests/test_description.py::test_did_codec_roundtrip[inverter-20481--12.5]`
- `tests/test_description.py::test_did_codec_roundtrip[inverter-20482-value5]`
- `tests/test_uds_services.py::test_read_did_errors`
- `tests/test_uds_services.py::test_read_identification_dids`
- `tests/test_uds_services.py::test_read_multiple_dids_multi_frame`

### SYS-013 Write data by identifier

Service 0x2E shall only write writable DIDs in the extended session with the required security level unlocked: default session gives NRC 0x7F, locked security NRC 0x33, read-only or unknown DID NRC 0x31, wrong length NRC 0x13; a written value shall be read back by 0x22 and change ECU behaviour where the DID is a limit.

- `tests/test_scenarios.py::test_uds_write_of_calibration_limit`
- `tests/test_uds_services.py::test_write_and_read_back_bytes_did`
- `tests/test_uds_services.py::test_write_did_preconditions`
- `tests/test_uds_services.py::test_write_limit_changes_monitor`

### SYS-014 ReadDTCInformation count and list

Service 0x19 sub-functions 0x01 (number of DTCs by status mask, format 0x01) and 0x02 (DTCs by status mask) shall report DTCs whose status ANDed with the mask is non-zero.

- `tests/test_dtc.py::test_mask_queries`
- `tests/test_uds_services.py::test_read_dtc_count_and_list`
- `tests/test_uds_services.py::test_read_dtc_info_length_errors`

### SYS-015 ReadDTCInformation snapshot and extended data

Service 0x19 sub-functions 0x04 (snapshot record by DTC number) and 0x06 (extended data record by DTC number) shall return the stored records with their DID layout; an unknown DTC or record number returns NRC 0x31.

- `tests/test_scenarios.py::test_motor_overtemperature_over_doip`
- `tests/test_uds_services.py::test_read_dtc_info_errors`
- `tests/test_uds_services.py::test_read_extended_data`
- `tests/test_uds_services.py::test_read_snapshot_record`

### SYS-016 Routine control

Service 0x31 shall start (0x01), stop (0x02) and request results (0x03) of the routines in the description, enforce their session and security preconditions (NRC 0x7F / 0x33), return NRC 0x24 for results before a start and NRC 0x31 for an unknown routine.

- `tests/test_scenarios.py::test_insulation_fault_and_measurement_routine`
- `tests/test_uds_services.py::test_routine_preconditions`
- `tests/test_uds_services.py::test_routine_start_stop`
- `tests/test_uds_services.py::test_routine_with_response_pending`

### SYS-017 Response pending

When a request needs longer than P2server the ECU shall send NRC 0x78 within P2server and the final response within P2*server; the tester shall extend its timeout to P2*client on 0x78.

- `tests/test_doip.py::test_response_pending_forwarded`
- `tests/test_uds_services.py::test_response_pending_repeated_before_p2star`
- `tests/test_uds_services.py::test_routine_with_response_pending`

### SYS-018 Tester present

Service 0x3E sub-function 0x00 shall answer 0x7E 0x00 and sub-function 0x80 (suppressPosRspMsgIndicationBit) shall be accepted without a positive response.

- `tests/test_doip.py::test_suppressed_tester_present_is_not_lost_comm`
- `tests/test_uds_services.py::test_tester_present`
- `tests/test_uds_services.py::test_tester_present_keeps_session_alive`
- `tests/test_uds_services.py::test_tester_present_length_errors`

### SYS-019 General negative responses

Unsupported services shall return NRC 0x11, unsupported sub-functions NRC 0x12 and malformed lengths NRC 0x13; for functionally addressed requests NRCs 0x11, 0x12, 0x31, 0x7E and 0x7F shall be suppressed.

- `tests/test_doip.py::test_functional_request_fans_out`
- `tests/test_uds_services.py::test_control_dtc_setting_subfunctions`
- `tests/test_uds_services.py::test_ecu_reset_length_error_keeps_session`
- `tests/test_uds_services.py::test_functional_addressing_suppresses_nrcs`
- `tests/test_uds_services.py::test_read_dtc_info_length_errors`
- `tests/test_uds_services.py::test_security_send_key_format_errors`
- `tests/test_uds_services.py::test_session_control_bad_subfunction_and_length`
- `tests/test_uds_services.py::test_tester_present_length_errors`
- `tests/test_uds_services.py::test_unsupported_service`

### SYS-020 ECU reset

Service 0x11 hard reset (0x01) shall answer 0x51 0x01 and return the ECU to the default session with security locked.

- `tests/test_uds_services.py::test_ecu_reset`
- `tests/test_uds_services.py::test_ecu_reset_length_error_keeps_session`

### SYS-021 Control DTC setting

Service 0x85 sub-function 0x02 (off) shall freeze DTC status updates while faults are injected and sub-function 0x01 (on) shall resume them; the service requires the extended session.

- `tests/test_dtc.py::test_dtc_setting_off_freezes_status`
- `tests/test_uds_services.py::test_control_dtc_setting`
- `tests/test_uds_services.py::test_control_dtc_setting_subfunctions`
- `tests/test_uds_services.py::test_dtc_setting_reenabled_on_default_session`

### SYS-022 ISO-TP segmentation

The ISO 15765-2 layer shall transfer single frames up to 7 bytes and multi-frame messages up to 4095 bytes with first frame, flow control (block size, STmin) and consecutive frames with a 4-bit sequence number.

- `tests/test_doip.py::test_uds_over_doip_to_can_ecus`
- `tests/test_isotp.py::test_flow_control_wait_then_continue`
- `tests/test_isotp.py::test_length_limits`
- `tests/test_isotp.py::test_multi_frame_roundtrip[300-0]`
- `tests/test_isotp.py::test_multi_frame_roundtrip[4095-32]`
- `tests/test_isotp.py::test_multi_frame_roundtrip[4095-8]`
- `tests/test_isotp.py::test_multi_frame_roundtrip[62-8]`
- `tests/test_isotp.py::test_multi_frame_roundtrip[8-8]`
- `tests/test_isotp.py::test_single_frame`
- `tests/test_isotp.py::test_stmin_encoding`
- `tests/test_isotp.py::test_stmin_respected`
- `tests/test_uds_services.py::test_read_multiple_dids_multi_frame`

### SYS-023 ISO-TP error handling

A consecutive frame with the wrong sequence number shall abort the reception without delivering data, a missing flow control shall abort the transmission after N_Bs and a missing consecutive frame shall abort the reception after N_Cr.

- `tests/test_isotp.py::test_missing_consecutive_frame_times_out`
- `tests/test_isotp.py::test_missing_flow_control_times_out`
- `tests/test_isotp.py::test_new_frame_interrupts_reception`
- `tests/test_isotp.py::test_overflow_flow_control_aborts_sender`
- `tests/test_isotp.py::test_too_many_flow_control_waits_abort`
- `tests/test_isotp.py::test_wrong_sequence_number_aborts`
- `tests/test_scenarios.py::test_corrupted_can_frame_in_response`

### SYS-024 DoIP vehicle identification

The DoIP entity shall answer UDP vehicle identification requests (plain, by EID, by VIN) with VIN, logical address, EID and GID, and shall stay silent for a non-matching EID or VIN.

- `tests/test_doip.py::test_udp_header_errors`
- `tests/test_doip.py::test_vehicle_identification`

### SYS-025 DoIP routing activation

Routing activation shall succeed (0x10) for tester source addresses 0x0E00-0x0FFF, be denied with 0x00 for other source addresses and with 0x06 for an unsupported activation type; diagnostic messages before activation shall be refused with diagnostic NACK 0x02.

- `tests/test_doip.py::test_activation_sa_different_from_registered`
- `tests/test_doip.py::test_diag_before_activation_is_refused`
- `tests/test_doip.py::test_protocol_values_match_iso_13400_2`
- `tests/test_doip.py::test_routing_activation_codes`

### SYS-026 DoIP diagnostic message acknowledgement

Every routed diagnostic message shall be acknowledged with 0x8002 before the response; an unknown target address shall get diagnostic NACK 0x03; a wrong protocol version pattern gets generic NACK 0x00, an unknown payload type 0x01 and an invalid payload length 0x04.

- `tests/test_doip.py::test_ack_precedes_routed_response`
- `tests/test_doip.py::test_entity_status_and_power_mode`
- `tests/test_doip.py::test_nack_raises_in_uds_transport`
- `tests/test_doip.py::test_protocol_values_match_iso_13400_2`
- `tests/test_doip.py::test_tcp_header_errors`
- `tests/test_doip.py::test_udp_header_errors`
- `tests/test_doip.py::test_unknown_target_address`

### SYS-027 DoIP alive check and inactivity

When all TCP sockets are registered, a new routing activation shall trigger an alive check of the registered sockets; a socket that does not answer within the alive-check time shall be closed and its slot given to the new tester; a socket without routing activation shall be closed after the initial inactivity time.

- `tests/test_doip.py::test_alive_check_frees_dead_socket`
- `tests/test_doip.py::test_alive_check_keeps_live_socket`
- `tests/test_doip.py::test_initial_inactivity_closes_socket`
- `tests/test_doip.py::test_same_sa_on_new_socket`

### SYS-028 Gateway routing

The gateway shall route DoIP diagnostic messages addressed to the BMS (0x1001) and inverter (0x1002) onto CAN ISO-TP, forward every response including 0x78, handle its own address 0x1000 locally and set its lost-communication DTC when a CAN ECU does not answer.

- `tests/test_doip.py::test_ack_precedes_routed_response`
- `tests/test_doip.py::test_functional_request_fans_out`
- `tests/test_doip.py::test_lost_communication_sets_gateway_dtc`
- `tests/test_doip.py::test_response_pending_forwarded`
- `tests/test_doip.py::test_suppressed_tester_present_is_not_lost_comm`
- `tests/test_doip.py::test_uds_over_doip_to_can_ecus`
- `tests/test_scenarios.py::test_aging_and_healing_over_doip`
- `tests/test_scenarios.py::test_cell_overvoltage_seen_over_doip`
- `tests/test_scenarios.py::test_clear_over_doip_redetects_active_fault`
- `tests/test_scenarios.py::test_corrupted_can_frame_in_response`
- `tests/test_scenarios.py::test_lin_pump_faults_reach_tester`
- `tests/test_scenarios.py::test_wrong_key_nrc_forwarded`

### SYS-029 XCP connection

The XCP-on-Ethernet (UDP) slave on the inverter shall answer CONNECT with its resource and size parameters, answer GET_STATUS and SYNCH (ERR_CMD_SYNCH), ignore commands other than CONNECT while disconnected, and reject unknown commands with ERR_CMD_UNKNOWN.

- `tests/test_xcp.py::test_connect_and_status`
- `tests/test_xcp.py::test_disconnected_slave_ignores_commands`
- `tests/test_xcp.py::test_pyxcp_master_interoperability`
- `tests/test_xcp.py::test_unknown_command`

### SYS-030 XCP measurement upload

SHORT_UPLOAD and SET_MTA/UPLOAD shall return the inverter's live measurement memory; addresses outside the memory map shall return ERR_OUT_OF_RANGE.

- `tests/test_xcp.py::test_pyxcp_master_interoperability`
- `tests/test_xcp.py::test_short_upload_and_upload_measurements`
- `tests/test_xcp.py::test_transfer_size_and_syntax_errors`
- `tests/test_xcp.py::test_upload_out_of_range`

### SYS-031 XCP calibration download

DOWNLOAD into the calibration area shall change the inverter calibration (motor over-temperature limit), which shall then change when the motor over-temperature DTC is set; DOWNLOAD outside the calibration area shall return ERR_WRITE_PROTECTED.

- `tests/test_xcp.py::test_calibration_changes_dtc_threshold`
- `tests/test_xcp.py::test_download_outside_calibration_is_write_protected`
- `tests/test_xcp.py::test_pyxcp_master_interoperability`
- `tests/test_xcp.py::test_transfer_size_and_syntax_errors`

### SYS-032 XCP DAQ

The slave shall support dynamic DAQ configuration (FREE/ALLOC_DAQ, ALLOC_ODT, ALLOC_ODT_ENTRY, SET_DAQ_PTR, WRITE_DAQ, SET_DAQ_LIST_MODE, START_STOP_DAQ_LIST, START_STOP_SYNCH) and send timestamped DTOs on event channels of 10 ms and 100 ms; the median sample period measured by the master shall be within 10 % of nominal.

- `tests/test_xcp.py::test_daq_configuration_errors`
- `tests/test_xcp.py::test_daq_prescaler`
- `tests/test_xcp.py::test_daq_processor_and_event_info`
- `tests/test_xcp.py::test_daq_rates`
- `tests/test_xcp.py::test_daq_resolution_and_clock`
- `tests/test_xcp.py::test_daq_sequence_errors`
- `tests/test_xcp.py::test_first_pid_counts_odts_of_previous_lists`

### SYS-033 LIN frame layer

The LIN 2.x layer shall compute protected identifiers with parity bits P0/P1, reject PIDs with wrong parity, use the classic checksum for frames 0x3C/0x3D and the enhanced checksum for all other frames, and detect a corrupted checksum.

- `tests/test_lin.py::test_classic_and_enhanced_checksum`
- `tests/test_lin.py::test_corrupted_checksum_detected_by_subscriber`
- `tests/test_lin.py::test_frame_time_and_schedule_slots`
- `tests/test_lin.py::test_protected_identifier[0-128]`
- `tests/test_lin.py::test_protected_identifier[1-193]`
- `tests/test_lin.py::test_protected_identifier[16-80]`
- `tests/test_lin.py::test_protected_identifier[32-32]`
- `tests/test_lin.py::test_protected_identifier[33-97]`
- `tests/test_lin.py::test_protected_identifier[60-60]`
- `tests/test_lin.py::test_protected_identifier[61-125]`
- `tests/test_lin.py::test_protected_identifier[63-191]`
- `tests/test_lin.py::test_wrong_parity_rejected`

### SYS-034 LIN schedule, sleep and wakeup

The BMS LIN master shall run a schedule table that polls the coolant pump slave; a go-to-sleep command (0x3C, first byte 0x00) shall put the cluster to sleep without raising communication DTCs, and a wakeup shall resume the schedule; node configuration ReadByIdentifier (0xB2, id 0) shall return the slave's supplier and function IDs.

- `tests/test_lin.py::test_frame_time_and_schedule_slots`
- `tests/test_lin.py::test_node_configuration_read_by_identifier`
- `tests/test_lin.py::test_schedule_drives_pump`
- `tests/test_lin.py::test_sleep_and_wakeup_without_false_dtc`

### SYS-035 LIN fault propagation

A coolant pump internal fault flag and a missing pump response shall set the BMS DTCs coolant_pump_fault and lin_pump_no_response, readable by a tester over DoIP through the gateway.

- `tests/test_lin.py::test_pump_internal_fault_sets_bms_dtc`
- `tests/test_lin.py::test_pump_no_response_sets_bms_dtc`
- `tests/test_scenarios.py::test_lin_pump_faults_reach_tester`

### SYS-036 BMS monitors

The BMS shall monitor cell over-voltage (limit from DID 0x4010), cell under-voltage, cell over-temperature and HV insulation resistance and set the matching DTCs with snapshot data.

- `tests/test_scenarios.py::test_cell_overtemperature_drives_pump_and_dtc`
- `tests/test_scenarios.py::test_cell_overvoltage_seen_over_doip`
- `tests/test_scenarios.py::test_cell_undervoltage_two_cycle_confirmation`
- `tests/test_scenarios.py::test_insulation_fault_and_measurement_routine`
- `tests/test_uds_services.py::test_write_limit_changes_monitor`

### SYS-037 Inverter monitors

The inverter shall monitor motor over-temperature (limit from calibration), phase over-current and the BMS status frame on the powertrain CAN, and set the matching DTCs when the status frame is missing (bus timeout).

- `tests/test_j1939.py::test_dm1_broadcast_with_bam_on_network`
- `tests/test_scenarios.py::test_bms_status_timeout_detected_by_inverter`
- `tests/test_scenarios.py::test_motor_overtemperature_over_doip`
- `tests/test_scenarios.py::test_phase_overcurrent_single_sample`
- `tests/test_scenarios.py::test_uds_write_of_calibration_limit`
- `tests/test_xcp.py::test_calibration_changes_dtc_threshold`

### SYS-038 J1939 identifiers

The J1939 codec shall build and decode 29-bit identifiers (priority, PDU1/PDU2 PGN, destination and source address) and decode SPN values with scale and offset.

- `tests/test_j1939.py::test_parse_identifier[217056256-expected0]`
- `tests/test_j1939.py::test_parse_identifier[417988857-expected3]`
- `tests/test_j1939.py::test_parse_identifier[419351279-expected1]`
- `tests/test_j1939.py::test_parse_identifier[485294063-expected2]`
- `tests/test_j1939.py::test_spn_190_decode`

### SYS-039 J1939 DM1 and BAM

The inverter shall broadcast DM1 (PGN 65226) every 1 s with lamp status and its active DTCs as SPN/FMI/occurrence count; a DM1 longer than 8 bytes shall be sent with the BAM transport protocol (TP.CM/TP.DT) with 50-200 ms between TP.DT packets, and a receiver shall reassemble it.

- `tests/test_j1939.py::test_bam_frames_and_reassembly`
- `tests/test_j1939.py::test_bam_receiver_errors`
- `tests/test_j1939.py::test_dm1_broadcast_with_bam_on_network`
- `tests/test_j1939.py::test_dm1_encoding`

### SYS-040 Verification evidence

The project shall generate a test report and a requirement-to-test trace matrix from each test run, fail CI if any requirement has no passing test or any test traces to no requirement, and check that the numbers in the README match the committed result files.

- `tests/test_results_consistency.py::test_candump_log_format`
- `tests/test_results_consistency.py::test_committed_results_are_consistent`
- `tests/test_results_consistency.py::test_doorstop_requirements_all_traced_by_this_suite`
- `tests/test_results_consistency.py::test_measurements_within_requirement_limits`
- `tests/test_results_consistency.py::test_readme_results_block_matches_committed_results`

