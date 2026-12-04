/*
 * SDCC port of the M28U F10 community mod's uv/code.c.
 * Compile with --stack-auto. The entry trampoline supplies the F11 stack.
 */
typedef unsigned char byte;
typedef unsigned int word;
typedef volatile __xdata byte *Aux;
typedef __idata byte *Buffer;

enum {
    CTRL = 0xA3, CMD, ADDR_M, ADDR_L, LENGTH, TX, REPLY, RX, FIFO,
    RX_COUNT = 0xAE, RETRY = 0xB0, IRQ,
    I2C_WRITE_END = 0x00, I2C_READ_END = 0x10,
    I2C_WRITE_MOT = 0x40, I2C_READ_MOT = 0x50,
    DPCD_WRITE = 0x80, DPCD_READ = 0x90,
};

/* F11 stock AUX reads the calibrated inner count at IRAM 0x44.
 * Copy the count as stock does. DJNZ direct takes the same instruction
 * cycles using ACC, including the stock 256-iteration behavior for zero.
 */
static void delay(byte periods) __naked
{
    periods;
    __asm
    00001$:
        mov a,0x44
    00002$:
        djnz acc,00002$
        djnz dpl,00001$
        ret
    __endasm;
}

static void reset_fifo(Aux aux)
{
    aux[FIFO] |= 3;
    aux[IRQ] = 0x3F;
}

static void start(Aux aux)
{
    aux[CTRL] &= 0xFE;
    aux[CTRL] |= 1;
}

static byte transfer(byte port, byte command, byte middle, byte low,
                     byte length, Buffer data)
{
    Aux aux = (Aux)(port ? 0x9F00 : 0x9D00);
    byte read = command & 0x10;
    byte offset = 0;
    byte retry = 0;
    byte poll, flags, count;

    if (read)
        aux[CTRL] |= 0x20;
    aux[CTRL] &= 0x7F;
    aux[RETRY] = (aux[RETRY] & 7) | 0xA0;
    reset_fifo(aux);
    aux[CMD] = command;
    aux[ADDR_M] = middle;
    aux[ADDR_L] = low;
    aux[LENGTH] = length - 1;
    if (!read) {
        for (count = 0; count < length; ++count)
            aux[TX] = data[count];
    }
    start(aux);

    while (retry < 7 && offset < length) {
        ++retry;
        delay(100);
        for (poll = 0; poll < 25; ++poll) {
            delay(1);
            flags = aux[IRQ];
            if (flags & 0x02 && !(flags & 0x20))
                goto cleanup;
            if (!(flags & 0x20))
                continue;
            if ((flags & 4) || (aux[REPLY] & (read ? 0x30 : 0xF0))) {
                if (!read)
                    goto cleanup;
                reset_fifo(aux);
                start(aux);
                break;
            }
            if (!read) {
                offset = length;
                break;
            }
            count = aux[RX_COUNT] & 0x1F;
            if (count > length - offset)
                goto cleanup;
            while (count--)
                data[offset++] = aux[RX];
            if (offset < length) {
                /* I2C-over-AUX: ADDR_L is the slave address, not a byte
                 * offset, so a short reply cannot be continued; fail and
                 * let the caller retry the whole read (review finding). */
                if (!(command & 0x80))
                    goto cleanup;
                reset_fifo(aux);
                aux[ADDR_L] = low + offset;
                aux[LENGTH] = length - offset - 1;
                start(aux);
            }
            break;
        }
    }

cleanup:
    aux[RETRY] &= 7;
    reset_fifo(aux);
    return offset == length;
}

static byte i2c(byte port, byte command, byte length, Buffer data)
{
    return transfer(port, command, 0, port ? 0x60 : 0x62, length, data);
}

static void end_read(byte port)
{
    byte discard;
    i2c(port, I2C_READ_END, 1, &discard);
}

static byte markers_match(byte port, byte page)
{
    byte buf[3];

    end_read(port);
    buf[0] = page + 1;
    buf[1] = 0x12;
    if (!i2c(port, I2C_WRITE_MOT, 2, buf))
        return 0;
    if (!i2c(port, I2C_READ_MOT, 3, buf) || buf[0] != 0x1C)
        return 0;
    if (!i2c(port, I2C_READ_END, 3, buf))
        return 0;
    return buf[2] == 0x63;
}

static void write_block(byte port, byte high, byte low, byte target, byte column)
{
    byte buf[3];
    byte attempt, pos, count, remaining;

    for (attempt = 0; attempt < 10; ++attempt) {
        end_read(port);
        buf[0] = high;
        buf[1] = low;
        buf[2] = target;
        if (!i2c(port, I2C_WRITE_MOT, 3, buf))
            continue;

        pos = 1;
        remaining = column ? 17 : 16;
        while (pos < remaining) {
            count = remaining - pos;
            if (count > 3)
                count = 3;
            if (column) {
                buf[0] = pos << 4;
                buf[1] = (pos + 1) << 4;
                buf[2] = (pos + 2) << 4;
                if (pos == 16)
                    buf[0] = 255;
            } else {
                buf[0] = target;
                buf[1] = target;
                buf[2] = target;
            }
            pos += count;
            if (!i2c(port, pos == remaining ? I2C_WRITE_END : I2C_WRITE_MOT, count, buf))
                break;
            if (pos == remaining)
                return;
        }
    }
}

void tcon_neutralize(void)
{
    byte buf[3];
    byte port, page, attempt, row;

    for (port = 0; port < 2; ++port) {
        if (!transfer(port, DPCD_READ, 4, 0, 3, buf) ||
            buf[0] != 0x38 || buf[1] != 0xEC || buf[2] != 0x11)
            return;
    }
    buf[0] = 0xC0;
    for (port = 0; port < 2; ++port) {
        if (!transfer(port, DPCD_WRITE, 1, 2, 1, buf))
            return;
    }
    for (page = 0x68; page <= 0x6C; page += 2) {
        for (attempt = 0; attempt < 10; ++attempt) {
            if (markers_match(0, page) && markers_match(1, page))
                break;
        }
        if (attempt == 10)
            continue;
        for (row = 0x10; row != 0; row += 0x10) {
            write_block(0, page, row, row, 0);
            write_block(1, page, row, row, 0);
        }
        write_block(0, page + 1, 0x10, 0, 1);
        write_block(1, page + 1, 0x10, 0, 1);
    }
    end_read(0);
    end_read(1);
}
