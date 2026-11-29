(function () {
    function injectMakePaymentButton() {
        var actions = document.querySelector(".for-login .page-card-actions, .for-login .login-content");
        if (!actions) return;
        if (document.getElementById("frappe-paynow-login-btn")) return;

        var wrap = document.createElement("div");
        wrap.id = "frappe-paynow-login-btn";
        wrap.style.marginTop = "12px";
        wrap.style.textAlign = "center";

        var link = document.createElement("a");
        link.href = "/paynow/pay";
        link.className = "btn btn-sm btn-success btn-block";
        link.style.width = "100%";
        link.style.fontWeight = "600";
        link.style.padding = "10px 16px";
        link.style.borderRadius = "8px";
        link.textContent = "Make Payment (Paynow)";

        wrap.appendChild(link);
        actions.appendChild(wrap);
    }

    if (typeof frappe !== "undefined" && frappe.ready) {
        frappe.ready(injectMakePaymentButton);
    }
    document.addEventListener("DOMContentLoaded", injectMakePaymentButton);
    window.addEventListener("hashchange", injectMakePaymentButton);
})();
