import serial

PORT = 'COM3'
BAUD = 9600
# HGM-8은 모델에 따라 32~36바이트를 보냅니다.
# 보내주신 데이터가 32바이트였으므로 32로 설정합니다.
PACKET_SIZE = 32


def parse_hgm8(raw_bytes):
    try:
        # 바이트를 문자열로 변환
        line = raw_bytes.decode('ascii', errors='ignore')

        # HGM-8 일반적인 데이터 위치 (장비 설정에 따라 1~2칸 차이날 수 있음)
        # @ 0956 00 1360 0 ... 형태일 때
        raw_weight = line[2:6]  # '0956'
        raw_height = line[8:13]  # '01360' (5자리로 들어오는 경우가 많음)

        print(f"Raw Weight : {raw_weight}")
        print(f"Raw Height : {raw_height}")
        weight = float(raw_weight) / 10
        height = float(raw_height) / 100

        return weight, height
    except Exception as e:
        return None, None


try:
    ser = serial.Serial(PORT, BAUD, timeout=1)
    ser.reset_input_buffer()
    print("HGM-8 장비 연결 완료. 측정을 시작하세요.")

    while True:
        # print(ser.read(32))
        if ser.in_waiting >= PACKET_SIZE:
            # 시작 문자가 나올 때까지 1바이트씩 버림 (동기화)
            if ser.read(1) == b'\x02':
                # 나머지 31바이트를 읽음
                remain_data = ser.read(PACKET_SIZE - 1)
                full_packet = b'\x02' + remain_data

                w, h = parse_hgm8(full_packet)

                if w and h:
                    print(f"독출 결과 >> 체중: {w}kg / 신장: {h}cm")

                # 측정 후 버퍼에 남은 잔여 데이터(엔터 등) 청소
                ser.reset_input_buffer()

except KeyboardInterrupt:
    print("\n중료")
finally:
    if 'ser' in locals(): ser.close()



# python -c "import serial; s = serial.Serial('COM3', 9600, timeout=1); print('성공:', s.is_open); s.close()"