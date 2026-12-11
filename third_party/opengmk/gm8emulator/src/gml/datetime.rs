use crate::{gml::Value, math::Real};
use time::{OffsetDateTime, PrimitiveDateTime, UtcOffset};

/// Sleep for T minus 1 millisecond, and busywait for the rest of the duration.
pub fn sleep(dur: std::time::Duration) {
    // TODO: find a more precise way to sleep?
    let begin = std::time::Instant::now();
    if let Some(sleep_time) = dur.checked_sub(std::time::Duration::from_millis(1)) {
        std::thread::sleep(sleep_time);
    }
    while std::time::Instant::now() < begin + dur {}
}

fn epoch() -> PrimitiveDateTime {
    time::macros::date!(1899 - 12 - 30).midnight()
}

fn now() -> time::OffsetDateTime {
    OffsetDateTime::now_utc()
        + time::Duration::seconds(UtcOffset::current_local_offset().unwrap_or(UtcOffset::UTC).whole_seconds().into())
}

pub fn now_as_nanos() -> u128 {
    let datetime = now();
    datetime.unix_timestamp_nanos().try_into().unwrap_or(0)
}

fn i32_to_month(m: i32) -> Option<time::Month> {
    use time::Month::*;
    Some(match m {
        1 => January,
        2 => February,
        3 => March,
        4 => April,
        5 => May,
        6 => June,
        7 => July,
        8 => August,
        9 => September,
        10 => October,
        11 => November,
        12 => December,
        _ => return None,
    })
}

#[derive(PartialEq, Eq, PartialOrd, Ord)]
pub struct DateTime(PrimitiveDateTime);

impl DateTime {
    pub fn now() -> Self {
        let dt = now();
        Self(dt.date().with_time(dt.time()))
    }

    pub fn from_nanos(nanos: u128) -> Self {
        // manual unix timestamp because we need a PrimitiveDateTime
        // also split into seconds and nanos because time::Duration::nanoseconds takes an i64
        Self(time::macros::date!(1970 - 1 - 1).midnight()
            + time::Duration::new((nanos / 1_000_000_000) as _, (nanos % 1_000_000_000) as _))
    }

    pub fn date(&self) -> Self {
        Self(self.0.date().midnight())
    }

    pub fn time(&self) -> Self {
        Self(epoch().date().with_time(self.0.time()))
    }

    pub fn from_ymd(y: i32, m: i32, d: i32) -> Option<Self> {
        // GM doesn't support BCE so we won't either
        time::Date::from_calendar_date(y, i32_to_month(m)?, d as _).ok().map(|d| Self(d.midnight()))
    }

    pub fn from_hms(h: i32, m: i32, s: i32) -> Option<Self> {
        epoch().date().with_hms(h as _, m as _, s as _).ok().map(|dt| Self(dt))
    }

    pub fn from_ymdhms(y: i32, mo: i32, d: i32, h: i32, mi: i32, s: i32) -> Option<Self> {
        time::Date::from_calendar_date(y, i32_to_month(mo)?, d as _)
                .and_then(|d| d.with_hms(h as _, mi as _, s as _))
                .ok()
                .map(Self)
    }

    pub fn shift_months(&self, amount: i64) -> Option<Self> {
        let index = i64::from(self.year()) * 12 + i64::from(self.month()) - 1 + amount;
        let year = i32::try_from(index.div_euclid(12)).ok()?;
        let month = i32_to_month(index.rem_euclid(12) as i32 + 1)?;
        let day = self.0.day().min(time::util::days_in_month(month, year));
        let date = time::Date::from_calendar_date(year, month, day).ok()?;
        Some(Self(date.with_time(self.0.time())))
    }

    pub fn shift_seconds(&self, amount: i64) -> Option<Self> {
        self.0.checked_add(time::Duration::seconds(amount)).map(Self)
    }

    pub fn seconds_between(&self, other: &Self) -> f64 {
        (self.0 - other.0).as_seconds_f64().abs()
    }

    pub fn days_in_month(&self) -> u8 {
        time::util::days_in_month(self.0.month(), self.year())
    }

    pub fn days_in_year(&self) -> u32 {
        u32::from(time::util::days_in_year(self.year()))
    }

    pub fn date_string(&self) -> String {
        #[cfg(windows)]
        if let Some(value) = self.windows_format(true) {
            return value;
        }
        format!("{:04}-{:02}-{:02}", self.year(), self.month(), self.day())
    }

    pub fn time_string(&self) -> String {
        #[cfg(windows)]
        if let Some(value) = self.windows_format(false) {
            return value;
        }
        format!("{:02}:{:02}:{:02}", self.hour(), self.minute(), self.second())
    }

    #[cfg(windows)]
    fn windows_format(&self, date: bool) -> Option<String> {
        #[repr(C)]
        struct SystemTime {
            year: u16,
            month: u16,
            weekday: u16,
            day: u16,
            hour: u16,
            minute: u16,
            second: u16,
            millisecond: u16,
        }
        #[link(name = "kernel32")]
        extern "system" {
            fn GetDateFormatW(locale: u32, flags: u32, value: *const SystemTime, format: *const u16,
                              output: *mut u16, capacity: i32) -> i32;
            fn GetTimeFormatW(locale: u32, flags: u32, value: *const SystemTime, format: *const u16,
                              output: *mut u16, capacity: i32) -> i32;
        }
        let value = SystemTime {
            year: u16::try_from(self.year()).ok()?,
            month: self.month() as u16,
            weekday: self.weekday() as u16 - 1,
            day: self.day() as u16,
            hour: self.hour() as u16,
            minute: self.minute() as u16,
            second: self.second() as u16,
            millisecond: self.0.millisecond(),
        };
        let mut output = [0; 128];
        const LOCALE_USER_DEFAULT: u32 = 0x0400;
        let length = unsafe {
            let capacity = output.len() as i32;
            if date {
                GetDateFormatW(LOCALE_USER_DEFAULT, 1, &value, std::ptr::null(), output.as_mut_ptr(), capacity)
            } else {
                GetTimeFormatW(LOCALE_USER_DEFAULT, 0, &value, std::ptr::null(), output.as_mut_ptr(), capacity)
            }
        };
        (length > 0).then(|| String::from_utf16_lossy(&output[..length as usize - 1]))
    }

    pub fn year(&self) -> i32 {
        self.0.date().year()
    }

    pub fn month(&self) -> u32 {
        (self.0.date().month() as u8).into()
    }

    pub fn day(&self) -> u32 {
        self.0.date().day().into()
    }

    pub fn day_of_year(&self) -> u32 {
        self.0.date().ordinal().into()
    }

    pub fn hour_of_year(&self) -> u32 {
        (self.day_of_year() - 1) * 24 + u32::from(self.0.time().hour())
    }

    pub fn minute_of_year(&self) -> u32 {
        self.hour_of_year() * 60 + u32::from(self.0.time().minute())
    }

    pub fn second_of_year(&self) -> u32 {
        self.minute_of_year() * 60 + u32::from(self.0.time().second())
    }

    pub fn hour(&self) -> u32 {
        self.0.time().hour().into()
    }

    pub fn minute(&self) -> u32 {
        self.0.time().minute().into()
    }

    pub fn second(&self) -> u32 {
        self.0.time().second().into()
    }

    pub fn week(&self) -> u32 {
        self.0.iso_week().into()
    }

    pub fn weekday(&self) -> u32 {
        self.0.weekday().number_from_sunday().into()
    }
}

impl From<DateTime> for Real {
    fn from(dt: DateTime) -> Self {
        let days = (dt.0.date() - epoch().date()).whole_days() as f64;
        let fraction = (dt.time().0 - epoch()).whole_milliseconds() as f64 / 86400000.0;
        Real::from(if days < 0.0 { days - fraction } else { days + fraction })
    }
}

impl From<DateTime> for Value {
    fn from(dt: DateTime) -> Self {
        Real::from(dt).into()
    }
}

impl From<Real> for DateTime {
    fn from(dt: Real) -> Self {
        let value: f64 = dt.into();
        let days = time::Duration::days(value.trunc() as i32 as i64);
        let ms = time::Duration::milliseconds((value.fract().abs() * 86400000.0).round() as i64);
        Self(epoch().checked_add(days + ms).unwrap_or_else(epoch))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn date_math_clamps_months_and_preserves_time() {
        let leap_day = DateTime::from_ymdhms(2024, 2, 29, 4, 5, 6).unwrap();
        assert_eq!(leap_day.days_in_month(), 29);
        assert_eq!(leap_day.days_in_year(), 366);
        let next_year = leap_day.shift_months(12).unwrap();
        assert_eq!((next_year.year(), next_year.month(), next_year.day(), next_year.hour()), (2025, 2, 28, 4));
        assert_eq!(next_year.seconds_between(&leap_day), 365.0 * 86400.0);
    }

    #[test]
    fn dates_before_epoch_round_trip_and_cross_midnight() {
        let date = DateTime::from_ymd(1899, 12, 29).unwrap();
        assert_eq!(f64::from(Real::from(date)), -1.0);
        let date = DateTime::from_ymdhms(1899, 12, 29, 23, 59, 59).unwrap();
        let value = Real::from(date);
        let next = DateTime::from(value).shift_seconds(1).unwrap();
        assert_eq!(Real::from(next), Real::from(0));
        assert!(DateTime::from(Real::from(f64::MAX)).shift_months(i64::from(i32::MAX)).is_none());
    }
}
