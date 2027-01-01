// Keep this client usable on old Qt WebEngine. No modules, fetch or CSS container units.
;(function () {
  'use strict'
  var main = document.querySelector('main')
  var card = document.getElementById('card')
  var hint = document.getElementById('hint')
  var send = document.getElementById('send')
  var ticket, busy, sending, timer, ready, pending
  var selected = 0,
    hintTimer
  function showHint() {
    clearTimeout(hintTimer)
    hint.style.opacity = '1'
    if (hint.textContent === 'Turn to choose') {
      hintTimer = setTimeout(function () {
        hint.style.opacity = '0'
      }, 3000)
    }
  }
  function fit() {
    var scale = Math.min(innerWidth / 800, innerHeight / 480)
    main.style.transform = 'scale(' + scale + ')'
    main.style.left = (innerWidth - 800 * scale) / 2 + 'px'
    main.style.top = (innerHeight - 480 * scale) / 2 + 'px'
  }
  function choose(i) {
    var rows = card.querySelectorAll('button')
    if (!rows.length || sending || pending) return
    showHint()
    selected = (i + rows.length) % rows.length
    for (var j = 0; j < rows.length; j++)
      rows[j].className = j === selected ? 'active' : ''
  }
  function update(next) {
    if (!ticket || ticket.id !== next.id) {
      selected = 0
      ready = Date.now() + 400
    }
    if (!ticket || next.html !== ticket.html) {
      card.innerHTML = next.html
      var rows = card.querySelectorAll('button')
      for (var i = 0; i < rows.length; i++) {
        rows[i].onclick = choose.bind(null, i)
        if (rows[i].scrollWidth > rows[i].clientWidth)
          rows[i].style.fontSize = '16px'
      }
      var question = card.querySelector('h2')
      if (question && next.prompt.length > 58) question.style.fontSize = '20px'
      hint.textContent = next.id ? 'Turn to choose' : 'USB / CONNECTED'
      send.textContent = !next.id
        ? ''
        : next.choices.length === 1
          ? 'Dismiss ↵'
          : 'Send ↵'
      ticket = next
      showHint()
      choose(selected)
    }
    if (next.status === 'stale')
      hint.textContent = 'Question changed · No reply sent'
    if (next.status === 'answered') hint.textContent = 'Reply sent ✓'
    if (next.status === 'stale' || next.status === 'answered') showHint()
  }
  function request(body) {
    clearTimeout(timer)
    busy = true
    sending = body.action === 'answer'
    var xhr = new XMLHttpRequest()
    xhr.open('POST', '/inbox')
    xhr.timeout = 2000
    xhr.setRequestHeader('Content-Type', 'application/json')
    xhr.setRequestHeader('X-Blood-Thing', 'dial')
    xhr.onloadend = function () {
      busy = sending = false
      var queued = pending
      pending = null
      try {
        if (xhr.status !== 200) throw Error()
        update(JSON.parse(xhr.responseText))
        if (queued && ticket.id === queued.id) return request(queued)
      } catch (e) {
        ticket = null
        card.textContent = 'Waiting for Dash…'
        send.textContent = ''
        hint.textContent = 'USB / DISCONNECTED'
        showHint()
      }
      timer = setTimeout(function () {
        request({ action: 'read' })
      }, 500)
    }
    xhr.send(JSON.stringify(body))
  }
  function press() {
    if (!ticket || !ticket.id || Date.now() < ready || sending || pending)
      return
    var body = { action: 'answer', index: selected, id: ticket.id }
    if (busy) pending = body
    else request(body)
  }
  send.onclick = press
  window.onresize = fit
  window.onwheel = function (e) {
    var delta = e.deltaX || e.deltaY
    if (delta) choose(selected + (delta > 0 ? 1 : -1))
    e.preventDefault()
  }
  window.onkeydown = function (e) {
    var k = e.keyCode
    if (k === 37 || k === 38) choose(selected - 1)
    else if (k === 39 || k === 40) choose(selected + 1)
    else if (k === 13 && !e.repeat) press()
    else if (k >= 49 && k <= 52 && ticket && k - 49 < ticket.choices.length)
      choose(k - 49)
    else if (k === 8 || k === 27) choose(0)
    else return
    e.preventDefault()
  }
  fit()
  request({ action: 'read' })
})()
