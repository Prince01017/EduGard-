/**
 * EduGard Single Page Application Dashboard Controller
 */

let lastSeenEventId = 0;
let hourlyChartInstance = null;
let donutChartInstance = null;
let currentWebcamStream = null;

document.addEventListener('DOMContentLoaded', () => {
    initClock();
    initNavigation();
    initStatsPolling();
    initEntryLogsTable();
    initStudentsTab();
    initSchedulesTab();
    initAnalyticsTab();
    initSettingsTab();
    initCameraControls();
});

/* ================= 1. Real-time Clock ================= */
function initClock() {
    const clockEl = document.getElementById('liveClock');
    const update = () => {
        const now = new Date();
        if (clockEl) {
            clockEl.textContent = now.toLocaleTimeString('en-US', {
                hour12: true,
                hour: '2-digit',
                minute: '2-digit',
                second: '2-digit'
            });
        }
    };
    update();
    setInterval(update, 1000);
}

/* ================= 2. Navigation Tabs ================= */
function initNavigation() {
    const navItems = document.querySelectorAll('.nav-item');
    const panes = document.querySelectorAll('.tab-pane');

    navItems.forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            const targetTab = item.getAttribute('data-tab');

            navItems.forEach(n => n.classList.remove('active'));
            panes.forEach(p => p.classList.remove('active'));

            item.classList.add('active');
            const targetPane = document.getElementById(`tab-${targetTab}`);
            if (targetPane) {
                targetPane.classList.add('active');
            }

            // Trigger specific tab refresh
            if (targetTab === 'logs') loadEntryLogs();
            if (targetTab === 'students') loadStudents();
            if (targetTab === 'schedules') loadSchedules();
            if (targetTab === 'analytics') loadAnalytics();
            if (targetTab === 'settings') loadSettings();
        });
    });
}

/* ================= 3. Live Stats & Events Polling ================= */
function initStatsPolling() {
    fetchStats();
    fetchLiveEvents();
    setInterval(fetchStats, 2000);
    setInterval(fetchLiveEvents, 1200);
}

async function fetchStats() {
    try {
        const res = await fetch('/api/stats');
        const data = await res.json();

        document.getElementById('statTotalScans').textContent = data.total_scans_today || 0;
        document.getElementById('statViolations').textContent = data.violations_today || 0;
        document.getElementById('statStudents').textContent = data.total_students || 0;
        document.getElementById('statClasses').textContent = data.total_schedules || 0;
        
        const fpsEl = document.getElementById('cameraFpsBadge');
        if (fpsEl) fpsEl.textContent = `${data.fps || 0} FPS`;

        // Update charts if on analytics tab
        if (hourlyChartInstance && data.hourly_data) {
            updateChartsWithData(data);
        }
    } catch (err) {
        console.error("Stats fetch error:", err);
    }
}

async function fetchLiveEvents() {
    try {
        const res = await fetch('/api/live_events');
        const data = await res.json();
        const container = document.getElementById('liveEventsContainer');
        if (!container) return;

        if (data.events && data.events.length > 0) {
            const latest = data.events[0];
            if (latest.id > lastSeenEventId) {
                // New event detected!
                if (latest.is_alert) {
                    window.soundManager.playViolationSiren();
                } else if (latest.status === 'FREE_TIME') {
                    window.soundManager.playSuccessChime();
                }
                lastSeenEventId = latest.id;
            }

            container.innerHTML = '';
            data.events.slice(0, 15).forEach(evt => {
                const card = document.createElement('div');
                let cardClass = 'event-card';
                let badgeClass = 'badge-freetime';
                let statusLabel = 'Free Time';

                if (evt.status === 'VIOLATION') {
                    cardClass += ' violation';
                    badgeClass = 'badge-violation';
                    statusLabel = 'VIOLATION: Outside Class';
                } else if (evt.status === 'UNREGISTERED') {
                    cardClass += ' unregistered';
                    badgeClass = 'badge-unknown';
                    statusLabel = 'Unregistered';
                }

                card.className = cardClass;
                card.innerHTML = `
                    <img src="${evt.snapshot_url || '/static/uploads/placeholder.png'}" 
                         class="event-thumb" 
                         onclick="openLightbox('${evt.snapshot_url}')" 
                         alt="Face Snapshot" 
                         onerror="this.src='data:image/svg+xml;utf8,<svg xmlns=\\'http://www.w3.org/2000/svg\\' width=\\'40\\' height=\\'40\\' fill=\\'%2394a3b8\\' viewBox=\\'0 0 24 24\\'><circle cx=\\'12\\' cy=\\'8\\' r=\\'4\\'/><path d=\\'M20 19v1a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6z\\'/></svg>'">
                    <div class="event-details">
                        <div class="event-header">
                            <span class="event-name">${evt.student_name}</span>
                            <span class="event-time">${evt.timestamp}</span>
                        </div>
                        <div class="event-schedule">
                            <span class="status-badge ${badgeClass}">${statusLabel}</span>
                            <span>${evt.class_name !== 'N/A' ? evt.class_name : ''}</span>
                        </div>
                    </div>
                `;
                container.appendChild(card);
            });
        }
    } catch (err) {
        console.error("Live events error:", err);
    }
}

/* ================= 4. Entry Logs Table ================= */
let logsPage = 0;
const logsLimit = 25;

function initEntryLogsTable() {
    const searchInput = document.getElementById('logSearchInput');
    const statusSelect = document.getElementById('logStatusFilter');
    const dateInput = document.getElementById('logDateFilter');
    const btnPrev = document.getElementById('btnPrevLogs');
    const btnNext = document.getElementById('btnNextLogs');

    if (searchInput) searchInput.addEventListener('input', () => { logsPage = 0; loadEntryLogs(); });
    if (statusSelect) statusSelect.addEventListener('change', () => { logsPage = 0; loadEntryLogs(); });
    if (dateInput) dateInput.addEventListener('change', () => { logsPage = 0; loadEntryLogs(); });
    
    if (btnPrev) btnPrev.addEventListener('click', () => {
        if (logsPage > 0) { logsPage--; loadEntryLogs(); }
    });
    if (btnNext) btnNext.addEventListener('click', () => {
        logsPage++; loadEntryLogs();
    });
}

async function loadEntryLogs() {
    const tbody = document.getElementById('entryLogsTableBody');
    if (!tbody) return;

    const search = document.getElementById('logSearchInput')?.value || '';
    const status = document.getElementById('logStatusFilter')?.value || 'ALL';
    const date = document.getElementById('logDateFilter')?.value || '';

    tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; padding: 24px; color: var(--text-muted);"><i class="fas fa-spinner fa-spin"></i> Loading records...</td></tr>`;

    try {
        const offset = logsPage * logsLimit;
        const res = await fetch(`/api/entries?limit=${logsLimit}&offset=${offset}&status=${encodeURIComponent(status)}&search=${encodeURIComponent(search)}&date=${encodeURIComponent(date)}`);
        const data = await res.json();

        if (!data.entries || data.entries.length === 0) {
            tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; padding: 30px; color: var(--text-muted);"><i class="fas fa-inbox" style="font-size:24px; display:block; margin-bottom:8px;"></i> No entry records found.</td></tr>`;
            return;
        }

        tbody.innerHTML = '';
        data.entries.forEach(row => {
            const tr = document.createElement('tr');
            let badgeHtml = '<span class="status-badge badge-freetime"><i class="fas fa-check"></i> Free Time</span>';
            if (row.status === 'VIOLATION') {
                badgeHtml = '<span class="status-badge badge-violation"><i class="fas fa-exclamation-triangle"></i> Violation</span>';
            } else if (row.status === 'UNREGISTERED') {
                badgeHtml = '<span class="status-badge badge-unknown"><i class="fas fa-question"></i> Unregistered</span>';
            }

            const emailBadge = row.email_sent 
                ? '<span style="color:#34d399; font-size:12px;"><i class="fas fa-envelope-circle-check"></i> Sent</span>'
                : '<span style="color:var(--text-dim); font-size:12px;">--</span>';

            tr.innerHTML = `
                <td>#${row.id}</td>
                <td>
                    <img src="${row.snapshot_path || ''}" 
                         class="table-thumb" 
                         onclick="openLightbox('${row.snapshot_path}')" 
                         alt="Snap"
                         onerror="this.src='data:image/svg+xml;utf8,<svg xmlns=\\'http://www.w3.org/2000/svg\\' width=\\'36\\' height=\\'36\\' fill=\\'%2364748b\\' viewBox=\\'0 0 24 24\\'><circle cx=\\'12\\' cy=\\'8\\' r=\\'4\\'/><path d=\\'M20 19v1a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6z\\'/></svg>'">
                </td>
                <td>
                    <strong style="color:#fff;">${row.student_name}</strong>
                    <div style="font-size:11px; color:var(--accent-blue);">${row.roll_no || 'N/A'}</div>
                </td>
                <td><span style="font-family:monospace; font-size:12px; color:var(--text-muted);">${row.timestamp}</span></td>
                <td>${badgeHtml}</td>
                <td>${row.class_name ? `<div>${row.class_name}</div><small style="color:var(--text-dim);">${row.classroom || ''}</small>` : '--'}</td>
                <td>${emailBadge}</td>
            `;
            tbody.appendChild(tr);
        });

        // Pagination text
        const pageIndicator = document.getElementById('logPageIndicator');
        if (pageIndicator) {
            const start = offset + 1;
            const end = Math.min(offset + logsLimit, data.total);
            pageIndicator.textContent = `Showing ${start}-${end} of ${data.total}`;
        }
    } catch (err) {
        console.error("Entry logs load error:", err);
    }
}

/* ================= 5. Students Management ================= */
function initStudentsTab() {
    const btnOpenModal = document.getElementById('btnOpenAddStudent');
    const btnCloseModal = document.getElementById('btnCloseAddStudent');
    const modal = document.getElementById('modalAddStudent');
    const form = document.getElementById('formAddStudent');

    if (btnOpenModal) btnOpenModal.addEventListener('click', () => {
        if (modal) modal.classList.add('active');
    });
    if (btnCloseModal) btnCloseModal.addEventListener('click', () => {
        if (modal) modal.classList.remove('active');
        stopStudentWebcam();
    });

    // Webcam capture inside modal
    const btnStartCam = document.getElementById('btnStartStudentCam');
    const btnCapturePhoto = document.getElementById('btnCaptureStudentPhoto');

    if (btnStartCam) btnStartCam.addEventListener('click', startStudentWebcam);
    if (btnCapturePhoto) btnCapturePhoto.addEventListener('click', captureStudentWebcamPhoto);

    if (form) {
        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            const submitBtn = form.querySelector('button[type="submit"]');
            submitBtn.disabled = true;
            submitBtn.innerHTML = `<i class="fas fa-spinner fa-spin"></i> Enrolling...`;

            const formData = new FormData(form);

            try {
                const res = await fetch('/api/students', {
                    method: 'POST',
                    body: formData
                });
                const data = await res.json();
                if (data.success) {
                    alert('Student profile and face enrolled successfully!');
                    form.reset();
                    if (modal) modal.classList.remove('active');
                    stopStudentWebcam();
                    loadStudents();
                    fetchStats();
                } else {
                    alert(`Error: ${data.error || 'Failed to register student'}`);
                }
            } catch (err) {
                alert(`Error registering student: ${err}`);
            } finally {
                submitBtn.disabled = false;
                submitBtn.innerHTML = `<i class="fas fa-user-plus"></i> Save & Enroll`;
            }
        });
    }
}

async function loadStudents() {
    const container = document.getElementById('studentsGrid');
    if (!container) return;

    try {
        const res = await fetch('/api/students');
        const data = await res.json();
        container.innerHTML = '';

        if (!data.students || data.students.length === 0) {
            container.innerHTML = `<p style="color:var(--text-muted); grid-column:1/-1; text-align:center; padding:40px;">No students registered yet. Click '+ Register Student' to add one.</p>`;
            return;
        }

        data.students.forEach(st => {
            const card = document.createElement('div');
            card.className = 'student-card';
            const photoSrc = st.photo_path || '/static/uploads/placeholder.png';

            card.innerHTML = `
                <img src="${photoSrc}" class="student-avatar" alt="${st.name}" 
                     onerror="this.src='data:image/svg+xml;utf8,<svg xmlns=\\'http://www.w3.org/2000/svg\\' width=\\'90\\' height=\\'90\\' fill=\\'%2338bdf8\\' viewBox=\\'0 0 24 24\\'><circle cx=\\'12\\' cy=\\'8\\' r=\\'4\\'/><path d=\\'M20 19v1a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6z\\'/></svg>'">
                <div class="student-name">${st.name}</div>
                <div class="student-roll"><i class="fas fa-id-card"></i> ${st.roll_no}</div>
                <div class="student-dept">${st.department}</div>
                <div style="font-size:12px; color:var(--text-dim); margin-bottom:14px;">
                    <i class="fas fa-envelope"></i> ${st.email || 'No email'}<br>
                    <i class="fas fa-calendar-check"></i> ${st.schedule_count} Active Class(es)
                </div>
                <div class="student-card-actions">
                    <button class="btn btn-secondary" style="flex:1; font-size:12px;" onclick="openAddScheduleForStudent(${st.id}, '${st.name}')">
                        <i class="fas fa-plus"></i> Add Class
                    </button>
                    <button class="btn btn-danger" style="padding:8px 12px;" onclick="deleteStudent(${st.id}, '${st.name}')">
                        <i class="fas fa-trash"></i>
                    </button>
                </div>
            `;
            container.appendChild(card);
        });
    } catch (err) {
        console.error("Load students error:", err);
    }
}

async function deleteStudent(id, name) {
    if (!confirm(`Are you sure you want to delete ${name} and their schedule?`)) return;
    try {
        const res = await fetch(`/api/students/${id}`, { method: 'DELETE' });
        const data = await res.json();
        if (data.success) {
            loadStudents();
            fetchStats();
        }
    } catch (err) {
        alert("Failed to delete student: " + err);
    }
}

function startStudentWebcam() {
    const video = document.getElementById('studentCamVideo');
    const container = document.getElementById('studentCamContainer');
    if (!video || !container) return;

    container.style.display = 'block';
    navigator.mediaDevices.getUserMedia({ video: true })
        .then(stream => {
            currentWebcamStream = stream;
            video.srcObject = stream;
            video.play();
        })
        .catch(err => {
            alert("Could not access camera: " + err);
        });
}

function stopStudentWebcam() {
    if (currentWebcamStream) {
        currentWebcamStream.getTracks().forEach(track => track.stop());
        currentWebcamStream = null;
    }
    const container = document.getElementById('studentCamContainer');
    if (container) container.style.display = 'none';
}

function captureStudentWebcamPhoto() {
    const video = document.getElementById('studentCamVideo');
    const canvas = document.getElementById('studentCamCanvas');
    const hiddenInput = document.getElementById('studentCapturedImage');
    const preview = document.getElementById('studentPhotoPreview');

    if (!video || !canvas) return;

    canvas.width = video.videoWidth || 640;
    canvas.height = video.videoHeight || 480;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

    const base64 = canvas.toDataURL('image/jpeg', 0.9);
    hiddenInput.value = base64;
    preview.src = base64;
    preview.style.display = 'block';

    stopStudentWebcam();
}

/* ================= 6. Schedule / Timetable Tab ================= */
function initSchedulesTab() {
    const btnOpen = document.getElementById('btnOpenAddSchedule');
    const btnClose = document.getElementById('btnCloseAddSchedule');
    const modal = document.getElementById('modalAddSchedule');
    const form = document.getElementById('formAddSchedule');

    if (btnOpen) btnOpen.addEventListener('click', () => {
        populateStudentSelect();
        if (modal) modal.classList.add('active');
    });
    if (btnClose) btnClose.addEventListener('click', () => {
        if (modal) modal.classList.remove('active');
    });

    if (form) {
        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            const formData = new FormData(form);
            const data = Object.fromEntries(formData.entries());

            try {
                const res = await fetch('/api/schedules', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(data)
                });
                const result = await res.json();
                if (result.success) {
                    if (modal) modal.classList.remove('active');
                    form.reset();
                    loadSchedules();
                    fetchStats();
                } else {
                    alert(`Error: ${result.error}`);
                }
            } catch (err) {
                alert(`Error saving schedule: ${err}`);
            }
        });
    }
}

async function populateStudentSelect(preselectedId = null) {
    const select = document.getElementById('schedStudentSelect');
    if (!select) return;
    const res = await fetch('/api/students');
    const data = await res.json();
    select.innerHTML = '<option value="">-- Select Student --</option>';
    data.students.forEach(st => {
        const opt = document.createElement('option');
        opt.value = st.id;
        opt.textContent = `${st.name} (${st.roll_no})`;
        if (preselectedId && st.id == preselectedId) opt.selected = true;
        select.appendChild(opt);
    });
}

function openAddScheduleForStudent(studentId, studentName) {
    populateStudentSelect(studentId);
    const modal = document.getElementById('modalAddSchedule');
    if (modal) modal.classList.add('active');
}

async function loadSchedules() {
    const tbody = document.getElementById('schedulesTableBody');
    if (!tbody) return;

    try {
        const res = await fetch('/api/schedules');
        const data = await res.json();
        tbody.innerHTML = '';

        if (!data.schedules || data.schedules.length === 0) {
            tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; padding:30px; color:var(--text-muted);">No schedules defined yet.</td></tr>`;
            return;
        }

        data.schedules.forEach(sc => {
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td><strong>${sc.student_name}</strong> <span style="font-size:11px; color:var(--accent-blue);">(${sc.student_roll || 'N/A'})</span></td>
                <td><strong style="color:var(--accent-cyan);">${sc.class_name}</strong></td>
                <td><span style="color:var(--text-muted);"><i class="fas fa-door-open"></i> ${sc.classroom || 'Room 101'}</span></td>
                <td><span style="font-size:12px; color:var(--text-dim);">${sc.days || 'All Days'}</span></td>
                <td><span style="font-family:monospace; color:#fbbf24; font-weight:600;">${sc.class_start_time} - ${sc.class_end_time}</span></td>
                <td>
                    <button class="btn btn-danger" style="padding:4px 10px; font-size:12px;" onclick="deleteSchedule(${sc.id})">
                        <i class="fas fa-trash"></i>
                    </button>
                </td>
            `;
            tbody.appendChild(tr);
        });
    } catch (err) {
        console.error("Load schedules error:", err);
    }
}

async function deleteSchedule(id) {
    if (!confirm('Delete this class schedule?')) return;
    try {
        const res = await fetch(`/api/schedules/${id}`, { method: 'DELETE' });
        const data = await res.json();
        if (data.success) {
            loadSchedules();
            fetchStats();
        }
    } catch (err) {
        alert("Failed to delete schedule: " + err);
    }
}

/* ================= 7. Analytics & Charts Tab ================= */
function initAnalyticsTab() {
    // Will be initialized when analytics tab is opened
}

function loadAnalytics() {
    fetchStats().then(() => {
        // Stats already fetched, update charts
    });
}

function updateChartsWithData(stats) {
    // 1. Hourly Chart
    const ctxHourly = document.getElementById('hourlyTrafficChart');
    if (ctxHourly && stats.hourly_data) {
        const labels = stats.hourly_data.map(d => d.hour);
        const violations = stats.hourly_data.map(d => d.violations);
        const normal = stats.hourly_data.map(d => d.normal);

        if (hourlyChartInstance) {
            hourlyChartInstance.data.labels = labels;
            hourlyChartInstance.data.datasets[0].data = violations;
            hourlyChartInstance.data.datasets[1].data = normal;
            hourlyChartInstance.update();
        } else {
            hourlyChartInstance = new Chart(ctxHourly, {
                type: 'bar',
                data: {
                    labels: labels.length ? labels : ['09:00', '10:00', '11:00', '12:00', '13:00', '14:00', '15:00', '16:00', '17:00'],
                    datasets: [
                        {
                            label: 'Violations Outside Class',
                            data: violations.length ? violations : [0, 0, 0, 0, 0, 0, 0, 0, 0],
                            backgroundColor: 'rgba(239, 68, 68, 0.75)',
                            borderRadius: 6
                        },
                        {
                            label: 'Authorized Scans',
                            data: normal.length ? normal : [0, 0, 0, 0, 0, 0, 0, 0, 0],
                            backgroundColor: 'rgba(56, 189, 248, 0.75)',
                            borderRadius: 6
                        }
                    ]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {
                        x: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#94a3b8' } },
                        y: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#94a3b8', beginAtZero: true } }
                    },
                    plugins: {
                        legend: { labels: { color: '#f8fafc' } }
                    }
                }
            });
        }
    }

    // 2. Donut Chart
    const ctxDonut = document.getElementById('statusDonutChart');
    if (ctxDonut) {
        const totalViolations = stats.violations_today || 0;
        const totalNormal = (stats.total_scans_today || 0) - totalViolations;

        if (donutChartInstance) {
            donutChartInstance.data.datasets[0].data = [totalNormal, totalViolations];
            donutChartInstance.update();
        } else {
            donutChartInstance = new Chart(ctxDonut, {
                type: 'doughnut',
                data: {
                    labels: ['Authorized / Free Time', 'Schedule Violations'],
                    datasets: [{
                        data: [totalNormal > 0 ? totalNormal : 1, totalViolations],
                        backgroundColor: ['#10b981', '#ef4444'],
                        borderWidth: 0
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: { position: 'bottom', labels: { color: '#f8fafc' } }
                    },
                    cutout: '70%'
                }
            });
        }
    }
}

/* ================= 8. Settings Tab & Email API Tester ================= */
function initSettingsTab() {
    const form = document.getElementById('formSettings');
    if (form) {
        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            const formData = new FormData(form);
            const data = Object.fromEntries(formData.entries());

            try {
                const res = await fetch('/api/settings', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(data)
                });
                const result = await res.json();
                if (result.success) {
                    alert('Settings updated successfully!');
                }
            } catch (err) {
                alert('Error updating settings: ' + err);
            }
        });
    }

    // Email API Tester Form
    const emailApiForm = document.getElementById('formSendEmailApi');
    const responseBox = document.getElementById('emailApiResponseBox');
    const btnSend = document.getElementById('btnTestSendEmail');

    if (emailApiForm) {
        emailApiForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            if (btnSend) {
                btnSend.disabled = true;
                btnSend.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Dispatching via API...';
            }

            const formData = new FormData(emailApiForm);
            const data = Object.fromEntries(formData.entries());

            try {
                const res = await fetch('/api/send_email', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(data)
                });
                const json = await res.json();

                if (responseBox) {
                    responseBox.style.display = 'block';
                    if (json.success) {
                        responseBox.style.background = 'rgba(16, 185, 129, 0.15)';
                        responseBox.style.border = '1px solid #10b981';
                        responseBox.style.color = '#34d399';
                        responseBox.innerHTML = `<strong>✓ Success (${json.status_code}):</strong> ${json.message}<br><small>Recipient: ${json.recipient}</small>`;
                    } else {
                        responseBox.style.background = 'rgba(239, 68, 68, 0.15)';
                        responseBox.style.border = '1px solid #ef4444';
                        responseBox.style.color = '#f87171';
                        responseBox.innerHTML = `<strong>✗ Failed (${json.status_code || 500}):</strong> ${json.message}`;
                    }
                }
            } catch (err) {
                if (responseBox) {
                    responseBox.style.display = 'block';
                    responseBox.style.background = 'rgba(239, 68, 68, 0.15)';
                    responseBox.style.border = '1px solid #ef4444';
                    responseBox.style.color = '#f87171';
                    responseBox.innerHTML = `<strong>✗ Network/API Error:</strong> ${err}`;
                }
            } finally {
                if (btnSend) {
                    btnSend.disabled = false;
                    btnSend.innerHTML = '<i class="fas fa-paper-plane"></i> Send Test Email via API';
                }
            }
        });
    }
}

async function loadSettings() {
    try {
        const res = await fetch('/api/settings');
        const settings = await res.json();

        for (const [key, val] of Object.entries(settings)) {
            const input = document.getElementById(`setting_${key}`);
            if (input) input.value = val;
        }
    } catch (err) {
        console.error("Load settings error:", err);
    }
}

/* ================= 9. Camera & Audio Controls ================= */
function initCameraControls() {
    // Snapshot button
    const btnSnap = document.getElementById('btnManualSnapshot');
    if (btnSnap) {
        btnSnap.addEventListener('click', async () => {
            const originalHtml = btnSnap.innerHTML;
            btnSnap.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Saving...';
            btnSnap.disabled = true;

            try {
                const res = await fetch('/api/camera/snapshot', { method: 'POST' });
                const data = await res.json();
                if (data.success) {
                    btnSnap.innerHTML = '<i class="fas fa-check" style="color:#10b981;"></i> Saved!';
                    setTimeout(() => {
                        btnSnap.innerHTML = originalHtml;
                        btnSnap.disabled = false;
                    }, 1200);
                    openLightbox(data.snapshot_url);
                } else {
                    alert('Could not capture snapshot: ' + (data.error || 'Unknown error'));
                    btnSnap.innerHTML = originalHtml;
                    btnSnap.disabled = false;
                }
            } catch (err) {
                alert('Snapshot error: ' + err);
                btnSnap.innerHTML = originalHtml;
                btnSnap.disabled = false;
            }
        });
    }

    // Toggle Overlay button
    const btnOverlay = document.getElementById('btnToggleOverlay');
    if (btnOverlay) {
        btnOverlay.addEventListener('click', async () => {
            try {
                const res = await fetch('/api/camera/toggle_overlay', { method: 'POST' });
                const data = await res.json();
                btnOverlay.classList.toggle('active', data.overlay_enabled);
            } catch (err) {
                console.error(err);
            }
        });
    }

    // Mute Audio button
    const btnMute = document.getElementById('btnToggleMute');
    if (btnMute) {
        btnMute.addEventListener('click', () => {
            const isMuted = window.soundManager.toggleMute();
            btnMute.classList.toggle('active', isMuted);
            btnMute.innerHTML = isMuted 
                ? '<i class="fas fa-volume-xmark"></i>' 
                : '<i class="fas fa-volume-high"></i>';
        });
    }
}

/* ================= 10. Lightbox Modal ================= */
function openLightbox(imgUrl) {
    const modal = document.getElementById('modalLightbox');
    const img = document.getElementById('lightboxImg');
    if (modal && img) {
        img.src = imgUrl;
        modal.classList.add('active');
    }
}

function closeLightbox() {
    const modal = document.getElementById('modalLightbox');
    if (modal) modal.classList.remove('active');
}
