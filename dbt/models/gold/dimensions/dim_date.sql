-- One row per calendar day. Whole years, because Power BI needs a date table without gaps.
select
    cast(day as date) as date_day,
    extract('day' from day) as day_of_month,
    dayname(day) as day_name,
    isodow(day) as day_of_week, -- 1 = Monday, 7 = Sunday
    extract('week' from day) as iso_week,
    isoyear(day) as iso_year, -- 1 January can belong to the last week of the year before
    extract('month' from day) as month,
    monthname(day) as month_name,
    cast(date_trunc('month', day) as date) as month_start,
    extract('quarter' from day) as quarter,
    extract('year' from day) as year,
    isodow(day) >= 6 as is_weekend
from generate_series(timestamp '2016-01-01', timestamp '2017-12-31', interval 1 day) as days (day)
