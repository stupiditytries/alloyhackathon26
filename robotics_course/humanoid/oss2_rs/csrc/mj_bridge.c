#include <mujoco/mujoco.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    mjModel* m;
    mjData* d;
    int state_size;
    int nu;
    int qpos_ids[29];
    int qvel_ids[29];
    double target_lo[29];
    double target_hi[29];
    double ctrl_lo[29];
    double ctrl_hi[29];
    int pit_geom;
    int n_surfaces;
    int n_balls;
    int support_geoms[32];
    int stage_surface_idx[16];
    int left_foot_body;
    int right_foot_body;
    int first_ball_body;
    int pole_q[4];
    int pole_v[4];
    int n_poles;
    double pole_period[4];
    double pole_phase[4];
    int ball_q[8];
    int ball_vz[8];
    int ball_geom[8];
} G1Mj;

typedef struct {
    double xyz[3];
    double vel[3];
    double yaw;
    double pitch;
    double upright;
    int32_t fallen_geom;
    uint32_t support;
    uint32_t stance;
    double ball_support_normal;
    double ball_support_normal_y;
    double support_ball_vz;
    double time;
    double pole_angle[2];
    double pole_omega[2];
    double left_foot[3];
    double right_foot[3];
    double ball_pos[3][3];
    double ball_q[3][3];
    double ball_vz[3];
} G1Readout;

G1Mj* g1_mj_create(const char* xml_path) {
    char err[1024] = {0};
    mjModel* m = mj_loadXML(xml_path, NULL, err, sizeof(err));
    if (!m) {
        fprintf(stderr, "mj_loadXML failed: %s\n", err);
        return NULL;
    }
    mjData* d = mj_makeData(m);
    if (!d) {
        mj_deleteModel(m);
        return NULL;
    }
    G1Mj* g = (G1Mj*)calloc(1, sizeof(G1Mj));
    g->m = m;
    g->d = d;
    g->state_size = mj_stateSize(m, mjSTATE_INTEGRATION);
    g->nu = m->nu;
    for (int i = 0; i < m->nu && i < 29; i++) {
        int j = m->actuator_trnid[2 * i];
        g->qpos_ids[i] = m->jnt_qposadr[j];
        g->qvel_ids[i] = m->jnt_dofadr[j];
        g->target_lo[i] = m->jnt_range[2 * j];
        g->target_hi[i] = m->jnt_range[2 * j + 1];
        g->ctrl_lo[i] = m->actuator_ctrlrange[2 * i];
        g->ctrl_hi[i] = m->actuator_ctrlrange[2 * i + 1];
    }
    g->pit_geom = mj_name2id(m, mjOBJ_GEOM, "pit");
    g->left_foot_body = mj_name2id(m, mjOBJ_BODY, "left_ankle_roll_link");
    g->right_foot_body = mj_name2id(m, mjOBJ_BODY, "right_ankle_roll_link");
    return g;
}

G1Mj* g1_mj_clone_model(const G1Mj* proto) {
    mjModel* m = mj_copyModel(NULL, proto->m);
    mjData* d = mj_makeData(m);
    G1Mj* g = (G1Mj*)malloc(sizeof(G1Mj));
    memcpy(g, proto, sizeof(G1Mj));
    g->m = m;
    g->d = d;
    return g;
}

void g1_mj_destroy(G1Mj* g) {
    if (!g) return;
    if (g->d) mj_deleteData(g->d);
    if (g->m) mj_deleteModel(g->m);
    free(g);
}

int g1_mj_state_size(const G1Mj* g) {
    return g->state_size;
}

int g1_mj_joint_index(const G1Mj* g, const char* joint_name) {
    int jid = mj_name2id(g->m, mjOBJ_JOINT, joint_name);
    if (jid < 0) return -1;
    for (int i = 0; i < g->nu; i++) {
        if (g->m->actuator_trnid[2 * i] == jid) return i;
    }
    return -1;
}

void g1_mj_configure_course(
    G1Mj* g,
    int n_surfaces, const char** surface_names,
    int n_balls, const char** ball_names,
    int n_poles, const char** pole_names, const double* pole_periods, const double* pole_phases
) {
    g->n_surfaces = n_surfaces;
    g->n_balls = n_balls;
    for (int i = 0; i < n_surfaces; i++) {
        g->support_geoms[i] = mj_name2id(g->m, mjOBJ_GEOM, surface_names[i]);
    }
    int min_ball_body = 1000000;
    for (int i = 0; i < n_balls; i++) {
        int gid = mj_name2id(g->m, mjOBJ_GEOM, ball_names[i]);
        g->support_geoms[n_surfaces + i] = gid;
        g->ball_geom[i] = gid;
        char bname[128];
        snprintf(bname, sizeof(bname), "%s_body", ball_names[i]);
        int bid = mj_name2id(g->m, mjOBJ_BODY, bname);
        if (bid < min_ball_body) min_ball_body = bid;
        int j0 = g->m->body_jntadr[bid];
        g->ball_q[i] = g->m->jnt_qposadr[j0];
        g->ball_vz[i] = g->m->jnt_dofadr[j0 + 2];
    }
    g->first_ball_body = min_ball_body;
    g->n_poles = n_poles;
    for (int i = 0; i < n_poles; i++) {
        char jname[128];
        snprintf(jname, sizeof(jname), "%s_joint", pole_names[i]);
        int jid = mj_name2id(g->m, mjOBJ_JOINT, jname);
        g->pole_q[i] = g->m->jnt_qposadr[jid];
        g->pole_v[i] = g->m->jnt_dofadr[jid];
        g->pole_period[i] = pole_periods[i];
        g->pole_phase[i] = pole_phases[i];
    }
}

void g1_mj_reset(G1Mj* g, double start_height, double start_x, const double* nominal) {
    mj_resetData(g->m, g->d);
    g->d->qpos[2] = start_height + 0.79;
    for (int i = 0; i < g->nu; i++) {
        g->d->qpos[g->qpos_ids[i]] = nominal[i];
    }
    mj_forward(g->m, g->d);
    double sole = 1e30;
    for (int gi = 0; gi < g->m->ngeom; gi++) {
        int bid = g->m->geom_bodyid[gi];
        if ((bid == g->left_foot_body || bid == g->right_foot_body) && g->m->geom_contype[gi] != 0) {
            double z = g->d->geom_xpos[3 * gi + 2] - g->m->geom_size[3 * gi];
            if (z < sole) sole = z;
        }
    }
    g->d->qpos[2] += start_height + 0.002 - sole;
    if (start_x != 0.0) {
        g->d->qpos[0] = start_x;
    }
    mj_forward(g->m, g->d);
}

void g1_mj_get_state(const G1Mj* g, double* out_buf) {
    mj_getState(g->m, g->d, out_buf, mjSTATE_INTEGRATION);
}

void g1_mj_set_state(G1Mj* g, const double* in_buf) {
    mj_setState(g->m, g->d, in_buf, mjSTATE_INTEGRATION);
    mj_forward(g->m, g->d);
    mj_setState(g->m, g->d, in_buf, mjSTATE_INTEGRATION);
}

void g1_mj_obs_terms(
    const G1Mj* g,
    const double* nominal,
    const int32_t* order,
    double* out_ang_vel,      // 3
    double* out_proj_grav,    // 3
    double* out_qpos_rel,     // 29
    double* out_qvel_rel      // 29
) {
    double rot[9];
    mju_quat2Mat(rot, g->d->qpos + 3);
    for (int i = 0; i < 3; i++) {
        out_ang_vel[i] = g->d->qvel[3 + i] * 0.2;
        out_proj_grav[i] = -rot[6 + i];
    }
    for (int i = 0; i < 29; i++) {
        int idx = order[i];
        out_qpos_rel[i] = g->d->qpos[g->qpos_ids[idx]] - nominal[idx];
        out_qvel_rel[i] = g->d->qvel[g->qvel_ids[idx]] * 0.05;
    }
}

void g1_mj_step_substeps(
    G1Mj* g,
    const double* target_in,
    const double* kp,
    const double* kd,
    int substeps,
    int clip_targets
) {
    double target[29];
    for (int i = 0; i < 29; i++) {
        double t = target_in[i];
        if (clip_targets) {
            if (t < g->target_lo[i]) t = g->target_lo[i];
            if (t > g->target_hi[i]) t = g->target_hi[i];
        }
        target[i] = t;
    }
    for (int s = 0; s < substeps; s++) {
        for (int p = 0; p < g->n_poles; p++) {
            int q = g->pole_q[p];
            int v = g->pole_v[p];
            double sign = (p == 0) ? 1.0 : -1.0;
            double tgt = sign * (0.45 + 0.64 * sin(2.0 * M_PI * g->d->time / g->pole_period[p] + g->pole_phase[p]));
            double frc = 70.0 * (tgt - g->d->qpos[q]) - 6.0 * g->d->qvel[v];
            if (frc < -72.0) frc = -72.0;
            if (frc > 72.0) frc = 72.0;
            g->d->qfrc_applied[v] = frc;
        }
        for (int i = 0; i < 29; i++) {
            double torque = kp[i] * (target[i] - g->d->qpos[g->qpos_ids[i]]) - kd[i] * g->d->qvel[g->qvel_ids[i]];
            if (torque < g->ctrl_lo[i]) torque = g->ctrl_lo[i];
            if (torque > g->ctrl_hi[i]) torque = g->ctrl_hi[i];
            g->d->ctrl[i] = torque;
        }
        mj_step(g->m, g->d);
    }
    mj_forward(g->m, g->d);
}

void g1_mj_readout(const G1Mj* g, G1Readout* out) {
    memset(out, 0, sizeof(*out));
    const double* qp = g->d->qpos;
    const double* qv = g->d->qvel;
    out->xyz[0] = qp[0];
    out->xyz[1] = qp[1];
    out->xyz[2] = qp[2];
    out->vel[0] = qv[0];
    out->vel[1] = qv[1];
    out->vel[2] = qv[2];
    double w = qp[3], qx = qp[4], qy = qp[5], qz = qp[6];
    out->yaw = atan2(2.0 * (w * qz + qx * qy), 1.0 - 2.0 * (qy * qy + qz * qz));
    double sp = 2.0 * (w * qy - qz * qx);
    if (sp < -1.0) sp = -1.0;
    if (sp > 1.0) sp = 1.0;
    out->pitch = asin(sp);
    out->upright = 1.0 - 2.0 * (qx * qx + qy * qy);
    out->time = g->d->time;

    int fallen = (out->upright < 0.68 || qp[2] < 0.73) ? 1 : 0;
    int total_sup = g->n_surfaces + g->n_balls;

    for (int ci = 0; ci < g->d->ncon; ci++) {
        const mjContact* c = &g->d->contact[ci];
        int a = c->geom[0];
        int b = c->geom[1];
        int orig_a = a;
        int body_a = g->m->geom_bodyid[a];
        if (body_a >= 1 && body_a < g->first_ball_body) {
            int tmp = a; a = b; b = tmp;
        }
        int body = g->m->geom_bodyid[b];
        if (!(body >= 1 && body < g->first_ball_body)) continue;
        if (a == g->pit_geom) {
            fallen = 1;
        }
        int sup_idx = -1;
        for (int si = 0; si < total_sup; si++) {
            if (g->support_geoms[si] == a) {
                sup_idx = si;
                break;
            }
        }
        if (sup_idx >= 0) {
            uint32_t foot = 0;
            if (body == g->left_foot_body) foot = 1;
            else if (body == g->right_foot_body) foot = 2;
            if (foot) {
                out->stance |= foot;
                out->support |= (1u << sup_idx);
                if (sup_idx >= g->n_surfaces) {
                    double sign = (orig_a == a) ? 1.0 : -1.0;
                    double normal = sign * c->frame[2];
                    if (normal > out->ball_support_normal) {
                        out->ball_support_normal = normal;
                        out->ball_support_normal_y = sign * c->frame[1];
                        int bidx = sup_idx - g->n_surfaces;
                        out->support_ball_vz = g->d->qvel[g->ball_vz[bidx]];
                    }
                }
            } else {
                fallen = 1;
            }
        }
    }
    out->fallen_geom = fallen;

    for (int p = 0; p < g->n_poles && p < 2; p++) {
        out->pole_angle[p] = g->d->qpos[g->pole_q[p]];
        out->pole_omega[p] = g->d->qvel[g->pole_v[p]];
    }
    for (int k = 0; k < 3; k++) {
        out->left_foot[k] = g->d->xpos[3 * g->left_foot_body + k];
        out->right_foot[k] = g->d->xpos[3 * g->right_foot_body + k];
    }
    for (int bi = 0; bi < g->n_balls && bi < 3; bi++) {
        int gi = g->ball_geom[bi];
        int qi = g->ball_q[bi];
        for (int k = 0; k < 3; k++) {
            out->ball_pos[bi][k] = g->d->geom_xpos[3 * gi + k];
            out->ball_q[bi][k] = g->d->qpos[qi + k];
        }
        out->ball_vz[bi] = g->d->qvel[g->ball_vz[bi]];
    }
}
