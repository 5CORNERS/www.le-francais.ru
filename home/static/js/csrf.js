function getCookie(name) {
    var cookieValue = null;
    if (document.cookie && document.cookie !== '') {
        var cookies = document.cookie.split(';');
        for (var i = 0; i < cookies.length; i++) {
            var cookie = jQuery.trim(cookies[i]);
            // Does this cookie string begin with the name we want?
            if (cookie.substring(0, name.length + 1) === (name + '=')) {
                cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                break;
            }
        }
    }
    return cookieValue;
}
var csrftoken = getCookie('csrftoken');

(function () {
    var CSRF_RE = /^[A-Za-z0-9]{32}(?:[A-Za-z0-9]{32})?$/;

    function syncFormCsrfTokens(root) {
        var fresh = getCookie('csrftoken');
        if (fresh && CSRF_RE.test(fresh)) {
            csrftoken = fresh;
            var container = root && root.querySelectorAll ? root : document;
            var inputs = container.querySelectorAll('input[name="csrfmiddlewaretoken"]');
            for (var i = 0; i < inputs.length; i++) {
                inputs[i].value = fresh;
            }
        }
        return fresh;
    }

    function isAuthForm(form) {
        if (!form) {
            return false;
        }
        var cls = ' ' + (form.className || '') + ' ';
        if (cls.indexOf(' login ') !== -1 || cls.indexOf(' signup ') !== -1 || cls.indexOf(' password_reset ') !== -1) {
            return true;
        }
        var action = (form.getAttribute('action') || '').toLowerCase();
        return (
            action.indexOf('/accounts/login') !== -1 ||
            action.indexOf('/accounts/signup') !== -1 ||
            action.indexOf('/accounts/password/reset') !== -1
        );
    }

    function resetSubmittingState() {
        var forms = document.querySelectorAll('form[data-csrf-submitting="1"]');
        for (var i = 0; i < forms.length; i++) {
            forms[i].removeAttribute('data-csrf-submitting');
        }
        var buttons = document.querySelectorAll('[data-csrf-disabled="1"]');
        for (var j = 0; j < buttons.length; j++) {
            buttons[j].disabled = false;
            buttons[j].removeAttribute('data-csrf-disabled');
        }
    }

    window.syncFormCsrfTokens = syncFormCsrfTokens;

    if (window.addEventListener) {
        window.addEventListener('pageshow', function () {
            resetSubmittingState();
            syncFormCsrfTokens(document);
        });
    }

    if (document.addEventListener) {
        document.addEventListener('submit', function (e) {
            var form = e.target;
            if (!form || form.tagName !== 'FORM') {
                return;
            }
            syncFormCsrfTokens(form);
            if (!isAuthForm(form)) {
                return;
            }
            if (form.getAttribute('data-csrf-submitting') === '1') {
                e.preventDefault();
                return;
            }
            if (e.defaultPrevented) {
                return;
            }
            form.setAttribute('data-csrf-submitting', '1');
            window.setTimeout(function () {
                if (form.getAttribute('data-csrf-submitting') !== '1') {
                    return;
                }
                var buttons = form.querySelectorAll('button[type="submit"], input[type="submit"]');
                for (var i = 0; i < buttons.length; i++) {
                    if (!buttons[i].disabled) {
                        buttons[i].disabled = true;
                        buttons[i].setAttribute('data-csrf-disabled', '1');
                    }
                }
            }, 0);
            window.setTimeout(resetSubmittingState, 10000);
        }, false);
    }
})();
