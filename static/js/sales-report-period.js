document.addEventListener("DOMContentLoaded", () => {
    const periodSelect = document.getElementById("id_period");
    const customFields = document.getElementById("custom-period-fields");
    const explanation = document.getElementById("period-explanation");
    const rangesElement = document.getElementById("reporting-period-ranges");

    if (!periodSelect || !customFields || !explanation || !rangesElement) {
        return;
    }

    const ranges = JSON.parse(rangesElement.textContent);
    const dateInputs = customFields.querySelectorAll('input[type="date"]');
    const formatDate = (value) => {
        const [year, month, day] = value.split("-").map(Number);
        const date = new Date(Date.UTC(year, month - 1, day));
        return new Intl.DateTimeFormat("en-US", {
            month: "long",
            day: "numeric",
            year: "numeric",
            timeZone: "UTC",
        }).format(date);
    };

    const updatePeriod = () => {
        const isCustom = periodSelect.value === "custom";
        customFields.hidden = !isCustom;

        if (!isCustom) {
            explanation.textContent = ranges[periodSelect.value] || "";
            return;
        }

        const [startDate, endDate] = [...dateInputs].map((input) => input.value);
        if (!startDate || !endDate) {
            explanation.textContent = "Choose both dates for this custom period.";
        } else if (startDate > endDate) {
            explanation.textContent = "The end date must be on or after the start date.";
        } else {
            explanation.textContent = `Showing ${formatDate(startDate)} – ${formatDate(endDate)}`;
        }
    };

    periodSelect.addEventListener("change", updatePeriod);
    dateInputs.forEach((input) => input.addEventListener("input", updatePeriod));
    dateInputs.forEach((input) => input.addEventListener("change", updatePeriod));
    updatePeriod();
});
